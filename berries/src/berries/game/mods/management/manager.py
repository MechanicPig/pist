"""Coordinate inventory queries, static loading and independent mod previews."""

from collections.abc import Iterable
from functools import cached_property
from itertools import chain, pairwise
from pathlib import Path
lazy from collections.abc import Callable, Iterator, Set as AbstractSet
lazy from typing import Self

from berries.game.mods.dependencies import (
    BuiltinVersions,
    DepGraph,
    removal_impact,
    resolve_mod_loading,
)
from berries.game.mods.inventory import ModInfo, ModInventory
from berries.game.mods.lists import BLACKLIST_FILENAME
from berries.game.mods.manifest import ModuleSpec
from berries.game.mods.paths import resolve_mod_path
from berries.game.mods.resolution.constraints import ModRequirement, ResolutionRules
from berries.game.mods.resolution.solver import select_mods
from berries.game.mods.scanner import ModScanner
from berries.game.mods.selection import ModSelection
lazy from berries.game.mods.dependencies import (
    DepImpact,
    LoadingStrategy,
    ModConflictRule,
    ModLoading,
)
lazy from berries.game.mods.resolution.solver import ResolutionIssue
lazy from berries.game.mods.scanner import ModScanError

from .plans import ModAddition, ModCheck, ModDisablePlan, ModEnablePlan, ModRemoval, ModResolvePlan
lazy from .inspection import ModView


def _filenames(names: str | Iterable[str]) -> Iterable[str]:
    return (names,) if isinstance(names, str) else names


def _discovery_key(mod: ModInfo) -> tuple[bool, str]:
    return not mod.is_archive, mod.filename


class ModManager:
    """Plan changes by filename and solve module requirements against one inventory."""

    def __init__(
        self,
        mods: Iterable[ModInfo] | DepGraph,
        *,
        disabled: str | Iterable[str] = (),
        skipped_filenames: str | Iterable[str] = (),
        occupied_filenames: str | Iterable[str] = (),
        builtin_versions: BuiltinVersions = BuiltinVersions(),
        loading_strategy: LoadingStrategy | None = None,
    ) -> None:
        self._builtin_versions = builtin_versions
        self._loading_strategy = loading_strategy
        self._graph = DepGraph(mods)
        self._skipped_filenames = tuple(_filenames(skipped_filenames))
        self._occupied_filenames = frozenset(
            chain(self.mods, self.skipped_filenames, _filenames(occupied_filenames))
        )
        disabled_files = frozenset(_filenames(disabled))
        if missing := disabled_files - self.mods.keys():
            raise ValueError(f'Incomplete inventory, missing disabled mods: {sorted(missing)}')
        self._current = self._selection(self.mods.keys() - disabled_files)

    @property
    def builtin_versions(self) -> BuiltinVersions:
        return self._builtin_versions

    @property
    def graph(self) -> DepGraph:
        return self._graph

    @property
    def selection(self) -> ModSelection:
        return self._current

    @property
    def skipped_filenames(self) -> tuple[str, ...]:
        """Unreadable mods still occupy their filenames in Mods."""
        return self._skipped_filenames

    def with_selection(self, selection: ModSelection) -> Self:
        """Use a new baseline over the same immutable inventory and discovery order."""
        manager = type(self)(
            self.graph,
            disabled=selection.disabled_set,
            skipped_filenames=self.skipped_filenames,
            occupied_filenames=self._occupied_filenames,
            builtin_versions=self.builtin_versions,
            loading_strategy=self._loading_strategy,
        )
        if manager.selection != selection:
            raise ValueError('Selection must partition this inventory in discovery order.')
        return manager

    @property
    def mods(self) -> frozendict[str, ModInfo]:
        return self.graph.mods

    @classmethod
    def from_game_dir(
        cls,
        game_dir: Path,
        *,
        whitelist_path: Path | None = None,
        temp_blacklist_path: Path | None = None,
        whitelist_full_override: bool = False,
        builtin_versions: BuiltinVersions = BuiltinVersions(),
        loading_strategy: LoadingStrategy | None = None,
        on_error: Callable[[ModScanError], None] | None = None,
    ) -> Self:
        """Detect built-in versions, with explicit overrides taking precedence.

        Manifest parse errors use dummy metadata. Mod read failures raise
        unless on_error returns. Game assembly errors always propagate.
        """
        inventory = ModScanner(
            game_dir,
            whitelist_path=whitelist_path,
            temp_blacklist_path=temp_blacklist_path,
            whitelist_full_override=whitelist_full_override,
            on_error=on_error,
        ).scan_manifests()
        detected = BuiltinVersions.from_game_dir(game_dir)
        return cls.from_inventory(
            inventory,
            builtin_versions=detected.override(builtin_versions),
            loading_strategy=loading_strategy,
        )

    @classmethod
    def from_inventory(
        cls,
        inventory: ModInventory,
        *,
        builtin_versions: BuiltinVersions = BuiltinVersions(),
        loading_strategy: LoadingStrategy | None = None,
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
            loading_strategy=loading_strategy,
        )

    def _selection(self, enabled: AbstractSet[str]) -> ModSelection:
        return ModSelection(
            enabled=tuple(f for f in self.mods if f in enabled),
            disabled=tuple(f for f in self.mods if f not in enabled),
        )

    def _load(self, enabled: AbstractSet[str]) -> ModLoading:
        return resolve_mod_loading(
            (mod for filename, mod in self.mods.items() if filename in enabled),
            builtin_versions=self.builtin_versions,
            strategy=self._loading_strategy,
        )

    def check(self) -> ModCheck:
        """Check the current selection without computing a change plan."""
        return ModCheck(
            self.selection,
            self._load(self.selection.enabled_set),
            graph=self.graph,
            builtin_versions=self.builtin_versions,
        )

    def inspect(self) -> ModView:
        """Build lookup tables for lists, dependency details and installation-wide repairs."""
        return self.check().inspect()

    def _iter_filenames(self, filenames: str | Iterable[str]) -> Iterator[str]:
        for filename in _filenames(filenames):
            if filename not in self.mods:
                raise ValueError(f'Unknown Mod filename: {filename!r}')
            yield filename

    def _requirement(self, target: str | ModuleSpec) -> ModRequirement:
        if isinstance(target, ModuleSpec):
            return ModRequirement(target.name, target)
        if not isinstance(target, str):
            raise TypeError('Expected a module name or ModuleSpec. Pass filenames to keep_enabled.')
        if target not in self.graph.by_name:
            raise ValueError(f'Unknown module name: {target!r}')
        return ModRequirement(target)

    @cached_property
    def _rules(self) -> ResolutionRules:
        return ResolutionRules(self.graph, self.builtin_versions)

    def _resolve(
        self,
        roots: Iterable[ModRequirement],
        fixed: AbstractSet[str],
        *,
        max_cycle_rounds: int | None,
        keep_disabled: str | Iterable[str] = (),
        conflicts: Iterable[ModConflictRule] = (),
        include_optional: bool = False,
    ) -> tuple[ModSelection, ModLoading, tuple[ResolutionIssue, ...]]:
        selected, loading = select_mods(
            self._rules,
            roots,
            fixed,
            replay=self._load,
            excluded=self._iter_filenames(keep_disabled),
            conflicts=conflicts,
            include_optional=include_optional,
            max_cycle_rounds=max_cycle_rounds,
        )
        return self._selection(fixed | selected.files), loading, selected.issues

    def resolve(
        self,
        targets: str | ModuleSpec | Iterable[str | ModuleSpec] = (),
        *,
        incremental: bool = False,
        keep_enabled: str | Iterable[str] = (),
        keep_disabled: str | Iterable[str] = (),
        conflicts: Iterable[ModConflictRule] = (),
        include_optional: bool = False,
        max_cycle_rounds: int | None = None,
    ) -> ModResolvePlan:
        """Solve for module names and versioned dependencies.

        Incremental resolution preserves enabled mods without requesting their dependencies.
        keep_enabled and keep_disabled take exact filenames. Dependency traversal starts
        with targets followed by keep_enabled, preserving order within each group.

        max_cycle_rounds counts the first selection and retries after a cycle or failed replay.
        The default is the greater of 32 and the number of mods in the inventory.
        """
        if isinstance(targets, (str, ModuleSpec)) or not isinstance(targets, Iterable):
            targets = (targets,)
        requests = chain(
            map(self._requirement, targets),
            (ModRequirement(filename=f) for f in self._iter_filenames(keep_enabled)),
        )
        selection, loading, issues = self._resolve(
            requests,
            self.selection.enabled_set if incremental else frozenset(),
            max_cycle_rounds=max_cycle_rounds,
            keep_disabled=keep_disabled,
            conflicts=conflicts,
            include_optional=include_optional,
        )
        return ModResolvePlan(
            selection,
            loading,
            selection.changes_from(self.selection),
            graph=self.graph,
            builtin_versions=self.builtin_versions,
            resolution_issues=issues,
        )

    def enable(
        self,
        filenames: str | Iterable[str],
        *,
        recursive: bool = False,
        keep_disabled: str | Iterable[str] = (),
        conflicts: Iterable[ModConflictRule] = (),
        include_optional: bool = False,
        max_cycle_rounds: int | None = None,
    ) -> ModEnablePlan:
        """Enable the exact mods requested. Only their dependencies may select versions."""
        enabled = self.selection.enabled_set
        files = self._iter_filenames(filenames)
        if recursive:
            selection, loading, issues = self._resolve(
                (ModRequirement(filename=f) for f in files),
                enabled,
                keep_disabled=keep_disabled,
                conflicts=conflicts,
                max_cycle_rounds=max_cycle_rounds,
                include_optional=include_optional,
            )
        else:
            if next(iter(_filenames(keep_disabled)), None) is not None:
                raise ValueError('keep_disabled requires recursive activation.')
            if next(iter(conflicts), None) is not None:
                raise ValueError('conflicts requires recursive activation.')
            if include_optional:
                raise ValueError('include_optional requires recursive activation.')
            if max_cycle_rounds is not None:
                raise ValueError('max_cycle_rounds requires recursive activation.')
            selection = self._selection(enabled.union(files))
            loading = self._load(selection.enabled_set)
            issues = ()
        return ModEnablePlan(
            selection,
            loading,
            selection.changes_from(self.selection),
            graph=self.graph,
            builtin_versions=self.builtin_versions,
            resolution_issues=issues,
        )

    def _impact(
        self, filenames: str | Iterable[str], scope: AbstractSet[str], *, dependents: bool = False
    ) -> tuple[set[str], DepImpact]:
        files = set(self._iter_filenames(filenames)) & scope
        impact = removal_impact(self.graph, files, scope, dependents=dependents)
        return files, impact

    def disable_impact(
        self, filenames: str | Iterable[str], *, dependents: bool = False
    ) -> DepImpact:
        """Consider only enabled mods, without replaying loading or solving versions."""
        _, impact = self._impact(filenames, self.selection.enabled_set, dependents=dependents)
        return impact

    def disable(
        self, filenames: str | Iterable[str], *, recursive: bool = False, dependents: bool = False
    ) -> ModDisablePlan:
        """Optionally include reverse dependents and/or unshared required dependencies."""
        enabled = self.selection.enabled_set
        files, impact = self._impact(filenames, enabled, dependents=dependents)
        if dependents:
            files.update(impact.affected)
        if recursive:
            files.update(impact.orphaned)
        selection = self._selection(enabled - files)
        loading = self._load(selection.enabled_set)
        return ModDisablePlan(
            selection,
            loading,
            selection.changes_from(self.selection),
            impact=impact,
            graph=self.graph,
            builtin_versions=self.builtin_versions,
        )

    def removal_impact(self, filenames: str | Iterable[str]) -> DepImpact:
        """Protect requirements of disabled mods too, without simulating loading."""
        _, impact = self._impact(filenames, self.mods.keys())
        return impact

    def remove(self, filenames: str | Iterable[str]) -> ModRemoval:
        """Preview the installation after removing only the specified files."""
        files, impact = self._impact(filenames, self.mods.keys())
        remaining = ModManager(
            (mod for filename, mod in self.mods.items() if filename not in files),
            disabled=self.selection.disabled_set - files,
            builtin_versions=self.builtin_versions,
            loading_strategy=self._loading_strategy,
        )
        selection = remaining.selection
        loading = remaining._load(selection.enabled_set)
        return ModRemoval(
            selection,
            loading,
            selection.changes_from(self.selection),
            graph=remaining.graph,
            builtin_versions=self.builtin_versions,
            removed=tuple(f for f in self.mods if f in files),
            impact=impact,
        )

    def _prepare_addition(
        self,
        mods: Path | ModInfo | Iterable[Path | ModInfo],
        on_error: Callable[[ModScanError], None] | None,
    ) -> tuple[Self, list[str]]:
        """Keep request order separate from the expanded inventory's discovery order."""
        if isinstance(mods, (Path, ModInfo)):
            mods = (mods,)
        expanded = list(self.mods.values())
        requested: list[str] = []
        filenames = {Path(name) for name in self._occupied_filenames}
        filenames.update((Path('Cache'), Path(BLACKLIST_FILENAME)))
        scanner = ModScanner(on_error=on_error)
        for source in mods:
            path = source.path if isinstance(source, ModInfo) else resolve_mod_path(source)
            filename = Path(path.name)
            if path.name in ('', '..') or filename in filenames:
                raise ValueError(f'Unavailable Mod filename: {path.name}')
            if isinstance(source, ModInfo):
                mod = source
            else:
                mod = scanner.read_mod_info(path)
                if mod is None:
                    continue
            filenames.add(filename)
            expanded.append(mod)
            requested.append(mod.filename)
        if not requested:
            return self, requested
        # Interleave new mods in scanner order only if the baseline follows it.
        # A custom registration order must survive unrelated additions.
        if all(a <= b for a, b in pairwise(map(_discovery_key, self.mods.values()))):
            expanded.sort(key=_discovery_key)
        preview = type(self)(
            expanded,
            disabled=chain(self.selection.disabled, requested),
            skipped_filenames=self.skipped_filenames,
            occupied_filenames=self._occupied_filenames,
            builtin_versions=self.builtin_versions,
            loading_strategy=self._loading_strategy,
        )
        return preview, requested

    def with_added(
        self,
        mods: Path | ModInfo | Iterable[Path | ModInfo],
        *,
        on_error: Callable[[ModScanError], None] | None = None,
    ) -> Self:
        """Extend the inventory with disabled candidates, without loading or solving."""
        preview, _ = self._prepare_addition(mods, on_error)
        return preview

    def add(
        self,
        mods: Path | ModInfo | Iterable[Path | ModInfo],
        *,
        on_error: Callable[[ModScanError], None] | None = None,
        keep_disabled: str | Iterable[str] = (),
        conflicts: Iterable[ModConflictRule] = (),
        include_optional: bool = False,
        max_cycle_rounds: int | None = None,
    ) -> ModAddition:
        """Preview incremental activation of new mods in request order.

        Only path inputs require a fresh read and can invoke on_error.
        """
        preview, requested = self._prepare_addition(mods, on_error)
        plan = preview.resolve(
            incremental=True,
            keep_enabled=requested,
            keep_disabled=keep_disabled,
            conflicts=conflicts,
            include_optional=include_optional,
            max_cycle_rounds=max_cycle_rounds,
        )
        return ModAddition(
            plan.selection,
            plan.loading,
            plan.selection.changes_from(self.selection),
            graph=plan.graph,
            builtin_versions=plan.builtin_versions,
            resolution_issues=plan.resolution_issues,
            added=tuple(f for f in plan.graph.mods if f not in self.mods),
        )
