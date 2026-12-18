"""Coordinate inventory queries, static loading and independent package previews."""

from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping
from collections.abc import Set as AbstractSet
from functools import cached_property
from itertools import chain
from pathlib import Path
from typing import Self

from berries.game.everest import Dependency, Version
lazy from berries.game.mod_scan import ModScanError, ModScanner

from .constraints import ModConflict, ModRequirement, PackageRules
from .dependencies import DepImpact, removal_impact
from .diagnostics import diagnose
from .graph import DepDeclaration, DepGraph
from .inspection import ModView
from .inventory import InstalledMod, ModInventory
from .lists import BLACKLIST_FILENAME
from .loading import ModLoading, resolve_mod_loading
from .plans import (
    ModAddition,
    ModCheck,
    ModDisablePlan,
    ModEnablePlan,
    ModPlan,
    ModRemoval,
    ModSelection,
)
from .resolution import ResolutionIssue, select_packages

type ModTarget = str | Dependency


def _requests(targets: Dependency | Iterable[ModTarget]) -> Iterable[ModTarget]:
    return (targets,) if isinstance(targets, (str, Dependency)) else targets


def _targets(targets: Iterable[str]) -> Iterable[str]:
    return (targets,) if isinstance(targets, str) else targets


class ModManager:
    """Reuse one manifest inventory for independent queries and side-effect-free plans."""

    def __init__(
        self,
        mods: Iterable[InstalledMod] | DepGraph,
        *,
        disabled: Iterable[str] = (),
        skipped_filenames: Iterable[str] = (),
        occupied_filenames: Iterable[str] = (),
        builtin_versions: Mapping[str, Version] = frozendict(),
    ) -> None:
        self._builtin_versions = frozendict(builtin_versions)  # pyright: ignore[reportCallIssue]
        self._graph = DepGraph(mods)
        self._skipped_filenames = tuple(_targets(skipped_filenames))
        self._occupied_filenames = frozenset(
            chain(self.mods, self.skipped_filenames, _targets(occupied_filenames))
        )
        disabled_files = frozenset(_targets(disabled))
        if missing := disabled_files - self.mods.keys():
            raise ValueError(f'Incomplete inventory, missing disabled packages: {sorted(missing)}')
        self._current = self._selection(self.mods.keys() - disabled_files)

    @property
    def builtin_versions(self) -> Mapping[str, Version]:
        return self._builtin_versions

    @property
    def graph(self) -> DepGraph:
        return self._graph

    @property
    def selection(self) -> ModSelection:
        return self._current

    @property
    def skipped_filenames(self) -> tuple[str, ...]:
        """Unreadable packages still occupy their filenames in Mods."""
        return self._skipped_filenames

    def with_selection(self, selection: ModSelection) -> Self:
        """Use a new baseline over the same immutable inventory and discovery order."""
        manager = type(self)(
            self.graph,
            disabled=selection.disabled_set,
            skipped_filenames=self.skipped_filenames,
            occupied_filenames=self._occupied_filenames,
            builtin_versions=self.builtin_versions,
        )
        if manager.selection != selection:
            raise ValueError('Selection must partition this inventory in discovery order.')
        return manager

    @property
    def mods(self) -> Mapping[str, InstalledMod]:
        return self.graph.mods

    @classmethod
    def from_game_dir(
        cls,
        game_dir: Path,
        *,
        whitelist_path: Path | None = None,
        temporary_blacklist_path: Path | None = None,
        whitelist_full_override: bool = False,
        builtin_versions: Mapping[str, Version] = frozendict(),
        on_error: Callable[[ModScanError], None] | None = None,
    ) -> Self:
        """Use dummy metadata on parse errors. Read failures raise unless on_error returns."""
        inventory = ModScanner(
            game_dir,
            whitelist_path=whitelist_path,
            temporary_blacklist_path=temporary_blacklist_path,
            whitelist_full_override=whitelist_full_override,
            on_error=on_error,
        ).scan_manifests()
        return cls.from_inventory(inventory, builtin_versions=builtin_versions)

    @classmethod
    def from_inventory(
        cls, inventory: ModInventory, *, builtin_versions: Mapping[str, Version] = frozendict()
    ) -> Self:
        """Reuse the complete set of manifests, without scanning again."""
        if not isinstance(inventory, ModInventory):
            raise TypeError('Expected ModInventory from scan_manifests().')
        return cls(
            inventory.mods,
            disabled=inventory.disabled_filenames,
            skipped_filenames=inventory.skipped_filenames,
            occupied_filenames=inventory.occupied_filenames,
            builtin_versions=builtin_versions,
        )

    def _selection(self, enabled: AbstractSet[str]) -> ModSelection:
        return ModSelection(
            enabled=tuple(f for f in self.mods if f in enabled),
            disabled=tuple(f for f in self.mods if f not in enabled),
        )

    def _check(self, selection: ModSelection, loading: ModLoading | None = None) -> ModCheck:
        if loading is None:
            loading = resolve_mod_loading(
                (self.mods[f] for f in selection.enabled),
                builtin_versions=self.builtin_versions,
            )
        issues = diagnose(
            loading,
            self.graph.by_name,
            selection.enabled_set,
            self.builtin_versions,
        )
        return ModCheck(selection, loading, issues)

    def check(self) -> ModCheck:
        """Check the current selection without computing a change plan."""
        return self._check(self.selection)

    def inspect(self) -> ModView:
        """Build lookup tables for lists, dependency details and installation-wide repairs."""
        return ModView(self.graph, self.check(), self.builtin_versions)

    def _target(self, target: str, *, allow_missing: bool = False) -> InstalledMod | str:
        """Resolve a selector to a particular file or an exact metadata name."""
        if target.startswith(('file:', 'name:')):
            kind, key = target.split(':', 1)
        else:
            kind, key = '', target
        available = self.graph.providers(key)
        if kind != 'name' and key in self.mods:
            if not kind and any(p.filename != key for p in available):
                raise ValueError(f'Ambiguous target {key!r}. Use file:{key} or name:{key}.')
            return self.mods[key]
        if kind == 'file' or (not available and not allow_missing):
            raise ValueError(f'Unknown Mod name or filename: {target!r}')
        return key

    def iter_dependencies(
        self, targets: Iterable[str], *, recursive: bool = False, include_optional: bool = False
    ) -> Iterator[DepDeclaration]:
        """Query raw declarations without selecting a particular version."""
        # Validate every selector before callers start consuming the traversal.
        roots = [self._target(target) for target in _targets(targets)]
        return self.graph.iter_dependencies(
            roots, recursive=recursive, include_optional=include_optional
        )

    def iter_dependents(
        self, targets: Iterable[str], *, recursive: bool = False, include_optional: bool = False
    ) -> Iterator[DepDeclaration]:
        """Find declarations of a name, including targets without an installed provider."""
        names: list[str] = []
        for target in _targets(targets):
            root = self._target(target, allow_missing=True)
            names.extend((root,) if isinstance(root, str) else root.metadata_names)
        return self.graph.iter_dependents(
            names, recursive=recursive, include_optional=include_optional
        )

    def _filenames(self, targets: Iterable[str]) -> set[str]:
        files: set[str] = set()
        for target in _targets(targets):
            root = self._target(target)
            if not isinstance(root, str):
                files.add(root.filename)
                continue
            options = {p.filename for p in self.graph.providers(root)}
            if len(options) != 1:
                raise ValueError(
                    f'Multiple providers for {target!r}. Use file: with one of {sorted(options)}.'
                )
            files.update(options)
        return files

    @cached_property
    def _rules(self) -> PackageRules:
        return PackageRules(self.graph, self.builtin_versions)

    def _resolve(
        self,
        targets: Iterable[ModTarget],
        fixed: AbstractSet[str],
        *,
        max_cycle_rounds: int | None,
        keep_disabled: Iterable[str] = (),
        conflicts: Iterable[ModConflict] = (),
        include_optional: bool = False,
    ) -> tuple[ModCheck, tuple[ResolutionIssue, ...]]:
        roots: list[ModRequirement] = []
        for target in _requests(targets):
            if isinstance(target, Dependency):
                roots.append(ModRequirement(target.name, target))
                continue
            root = self._target(target)
            if isinstance(root, str):
                roots.append(ModRequirement(root))
            else:
                roots.append(ModRequirement(filename=root.filename))
        excluded: defaultdict[tuple[str, ...], list[ModRequirement]] = defaultdict(list)
        for target in _targets(keep_disabled):
            root = self._target(target)
            if isinstance(root, str):
                files = tuple(dict.fromkeys(p.filename for p in self.graph.providers(root)))
                excluded[files].extend(
                    ModRequirement(root, filename=f, excluded=True) for f in files
                )
            else:
                excluded[(root.filename,)].append(
                    ModRequirement(filename=root.filename, excluded=True)
                )
        selected, loading = select_packages(
            self._rules,
            roots,
            fixed,
            excluded=excluded,
            conflicts=conflicts,
            include_optional=include_optional,
            max_cycle_rounds=max_cycle_rounds,
        )
        return self._check(self._selection(fixed | selected.files), loading), selected.issues

    def resolve(
        self,
        targets: Dependency | Iterable[ModTarget],
        *,
        keep_enabled: Dependency | Iterable[ModTarget] = (),
        keep_disabled: Iterable[str] = (),
        conflicts: Iterable[ModConflict] = (),
        include_optional: bool = False,
        max_cycle_rounds: int | None = None,
    ) -> ModPlan:
        """Solve a complete selection. Use Dependency for versioned or uninstalled targets.

        max_cycle_rounds counts the first selection and retries after a cycle or failed replay.
        The default is the greater of 32 and the number of packages in the inventory.
        """
        check, issues = self._resolve(
            chain(_requests(targets), _requests(keep_enabled)),
            frozenset(),
            max_cycle_rounds=max_cycle_rounds,
            keep_disabled=keep_disabled,
            conflicts=conflicts,
            include_optional=include_optional,
        )
        return ModPlan(check, check.selection.changes_from(self.selection), issues)

    def enable(
        self,
        targets: Iterable[str],
        *,
        recursive: bool = False,
        include_optional: bool = False,
        max_cycle_rounds: int | None = None,
    ) -> ModEnablePlan:
        """Preserve the current selection. Optional expansion is explicit and recursive."""
        enabled = self.selection.enabled_set
        if recursive:
            check, issues = self._resolve(
                targets,
                enabled,
                max_cycle_rounds=max_cycle_rounds,
                include_optional=include_optional,
            )
        else:
            if include_optional:
                raise ValueError('include_optional requires recursive activation.')
            if max_cycle_rounds is not None:
                raise ValueError('max_cycle_rounds requires recursive activation.')
            check = self._check(self._selection(enabled | self._filenames(targets)))
            issues = ()
        return ModEnablePlan(check, check.selection.changes_from(self.selection), issues)

    def _impact(
        self, targets: Iterable[str], scope: AbstractSet[str], *, dependents: bool = False
    ) -> tuple[set[str], DepImpact]:
        files = self._filenames(targets) & scope
        impact = removal_impact(self.graph, files, scope, dependents=dependents)
        return files, impact

    def disable_impact(self, targets: Iterable[str], *, dependents: bool = False) -> DepImpact:
        """Consider only enabled packages, without replaying loading or solving versions."""
        _, impact = self._impact(targets, self.selection.enabled_set, dependents=dependents)
        return impact

    def disable(
        self, targets: Iterable[str], *, recursive: bool = False, dependents: bool = False
    ) -> ModDisablePlan:
        """Optionally include reverse dependents and/or unshared required dependencies."""
        enabled = self.selection.enabled_set
        files, impact = self._impact(targets, enabled, dependents=dependents)
        if dependents:
            files.update(impact.affected)
        if recursive:
            files.update(impact.orphaned)
        selection = self._selection(enabled - files)
        return ModDisablePlan(
            self._check(selection), selection.changes_from(self.selection), impact
        )

    def removal_impact(self, targets: Iterable[str]) -> DepImpact:
        """Protect requirements of disabled packages too, without simulating loading."""
        _, impact = self._impact(targets, self.mods.keys())
        return impact

    def remove(self, targets: Iterable[str]) -> ModRemoval:
        """Preview the installation after removing only the specified files."""
        files, impact = self._impact(targets, self.mods.keys())
        remaining = ModManager(
            (mod for filename, mod in self.mods.items() if filename not in files),
            disabled=self.selection.disabled_set - files,
            builtin_versions=self.builtin_versions,
        )
        return ModRemoval(
            removed=tuple(f for f in self.mods if f in files),
            impact=impact,
            check=remaining.check(),
        )

    def add(
        self,
        paths: Iterable[Path],
        *,
        on_error: Callable[[ModScanError], None] | None = None,
        max_cycle_rounds: int | None = None,
    ) -> ModAddition:
        """Preview additions with the same manifest and read-error policy as from_game_dir."""
        packages = list(self.mods.values())
        roots: list[str] = []
        filenames = {Path(name) for name in self._occupied_filenames}
        filenames.update((Path('Cache'), Path(BLACKLIST_FILENAME)))
        for path in paths:
            if path.name in ('', '..'):
                path = path.resolve()
            if not path.name or Path(path.name) in filenames:
                raise ValueError(f'Unavailable Mod filename: {path.name}')
            package = ModScanner(path.parent, on_error=on_error).read_installed_mod(path)
            if package is None:
                continue
            filenames.add(Path(path.name))
            packages.append(package)
            roots.append(f'file:{path.name}')
        packages.sort(key=lambda mod: (not mod.is_archive, mod.filename))
        preview = ModManager(
            packages,
            disabled=self.selection.disabled_set,
            builtin_versions=self.builtin_versions,
        )
        check, issues = preview._resolve(
            roots, self.selection.enabled_set, max_cycle_rounds=max_cycle_rounds
        )
        added = tuple(mod.filename for mod in packages if mod.filename not in self.mods)
        changes = check.selection.changes_from(self.selection)
        return ModAddition(added, ModEnablePlan(check, changes, issues))
