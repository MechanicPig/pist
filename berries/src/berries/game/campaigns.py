"""Resolve the campaign maps that Everest makes available at runtime.

Everest enumerates mods by file name, but a mod may defer its
content crawl until one of its manifest entries has its required dependencies.
Later crawls replace an earlier asset with the same virtual path.  This module
models that content-facing view without making the UI reproduce loader rules.
"""

from dataclasses import dataclass, replace
from pathlib import Path
lazy from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
    Set as AbstractSet,
)
lazy from typing import Self

from . import collab, content, dialog, dialog_keys, levels, vanilla
from .installation import GameInstallation
from .map_hiders import MapHiderRules
from .maps import ModMap
from .mods.dependencies import BuiltinVersions, ModLoadingIssue, UnsatisfiedDep, resolve_mod_loading
from .mods.paths import mods_dir
from .mods.scanner import ModScanner, ModScanReport
lazy from .map_hiders import MapHiderIssue, MapHiderResolution
lazy from .maps import Map
lazy from .mods.dependencies import LoadingStrategy
lazy from .mods.local import LocalMod
lazy from .mods.scanner import ModScanError, ModSnapshot

__all__ = [
    'COLLAB_UTILS2',
    'Campaign',
    'CampaignCatalog',
    'CatalogIssue',
    'CollabHubCampaign',
    'CollabSubCampaign',
    'MapOverride',
    'ModCampaign',
    'ModLoadingIssue',
    'ReservedCampaignIssue',
    'UnsatisfiedDep',
    'VanillaCampaign',
    'resolve_campaign_refs',
]

COLLAB_UTILS2 = 'CollabUtils2'


@dataclass(frozen=True)
class ReservedCampaignIssue:
    """Mod maps using the reserved Celeste LevelSet, with original-map SID collisions."""

    campaign: ModCampaign
    conflicting_sids: tuple[str, ...]


type CatalogIssue = ModLoadingIssue | ReservedCampaignIssue | MapHiderIssue


@dataclass(frozen=True)
class MapOverride:
    """One map asset replaced by a later Everest content crawl."""

    map_file: content.ContentPath
    previous: Map
    replacement: Map


@dataclass(frozen=True)
class Campaign:
    """Shared map grouping and Dialog identity for concrete campaign types."""

    directory: content.ContentPath
    levels: tuple[levels.Level, ...]

    def __post_init__(self) -> None:
        content.validate_campaign_dir_path(self.directory)

    @property
    def dialog_key(self) -> str:
        """Return the Dialog key derived from this LevelSet directory."""
        return dialog_keys.campaign_dir_key(self.directory)

    @property
    def dialog_keys(self) -> tuple[str, ...]:
        """Return the candidate Dialog keys for this campaign's name."""
        return dialog_keys.campaign_keys(self.dialog_key)

    @property
    def ref(self) -> str:
        """Return this directory in CollabUtils2 journal-reference form."""
        return self.directory.relative_to(content.MAPS_DIR).as_posix()

    @property
    def map_count(self) -> int:
        """Return the number of concrete Side maps in this Campaign."""
        return sum(len(level.maps) for level in self.levels)

    def iter_maps(self) -> Iterator[Map]:
        """Yield every Map in Level order, then A/B/C Side order."""
        for level in self.levels:
            yield from level.maps

    def uses_mod(self, mod: LocalMod) -> bool:
        """Return whether any map in this campaign is supplied by this physical Mod."""
        return any(
            isinstance(map_file, ModMap) and map_file.mod == mod for map_file in self.iter_maps()
        )

    def iter_sides(self) -> Iterator[levels.LevelRef]:
        """Yield every Level and available Side in stable display order."""
        for level in self.levels:
            for side in level.sides:
                yield level, side


@dataclass(frozen=True)
class ModCampaign(Campaign):
    """One Mod LevelSet assembled from active maps across mods."""

    @property
    def uses_vanilla_campaign(self) -> bool:
        """Return whether Mod maps claim Everest's reserved ``Celeste`` LevelSet."""
        return self.directory == content.MAPS_DIR / 'Celeste'


@dataclass(frozen=True)
class VanillaCampaign(Campaign):
    """The original game's campaign, distinct from Mod LevelSets."""

    @property
    def dialog_key(self) -> str:
        """Return the original game's campaign key, independent of its root directory."""
        return 'Celeste'


@dataclass(frozen=True, kw_only=True)
class CollabSubCampaign(ModCampaign):
    """A Collab LevelSet other than its hub, hidden from ordinary map selection."""

    collab_id: str


@dataclass(frozen=True, kw_only=True)
class CollabHubCampaign(ModCampaign):
    """A Collab's canonical 0-Lobbies campaign, displayed under its collection title."""

    collab_id: str


@dataclass(frozen=True)
class CampaignCatalog:
    """The active Maps assets and their grouping after one Everest-style load.

    Load a new catalog to resolve a changed installation.
    """

    campaigns: tuple[Campaign, ...]
    hidden_campaigns: tuple[Campaign, ...]
    overrides: tuple[MapOverride, ...]
    loaded_mods: Mapping[LocalMod, ModSnapshot]
    unloaded_mods: tuple[ModSnapshot, ...]
    dialogs: dialog.Catalog
    issues: tuple[CatalogIssue, ...] = ()

    def mod_for(self, map_file: Map) -> ModSnapshot | None:
        """Look up the mod's scan in this catalog, including overridden assets."""
        return self.loaded_mods.get(map_file.mod) if isinstance(map_file, ModMap) else None

    @classmethod
    def from_game_dir(
        cls,
        game_dir: Path,
        *,
        scan_report: ModScanReport | None = None,
        loading_strategy: LoadingStrategy | None = None,
        dialog_languages: Collection[str] | None = None,
        map_hider_rules: MapHiderRules | None = None,
        on_error: Callable[[dialog.DialogReadError], None] | None = None,
        on_scan_error: Callable[[ModScanError], None] | None = None,
    ) -> Self:
        """Load a catalog with a fresh installation. See from_installation for options."""
        return cls.from_installation(
            GameInstallation(game_dir),
            scan_report=scan_report,
            loading_strategy=loading_strategy,
            dialog_languages=dialog_languages,
            map_hider_rules=map_hider_rules,
            on_error=on_error,
            on_scan_error=on_scan_error,
        )

    @classmethod
    def from_installation(
        cls,
        installation: GameInstallation,
        *,
        scan_report: ModScanReport | None = None,
        loading_strategy: LoadingStrategy | None = None,
        dialog_languages: Collection[str] | None = None,
        map_hider_rules: MapHiderRules | None = None,
        on_error: Callable[[dialog.DialogReadError], None] | None = None,
        on_scan_error: Callable[[ModScanError], None] | None = None,
    ) -> Self:
        """Load original and enabled Mod content, retaining structured loading issues.

        Reuse the installation's assembly detection and optionally a content scan
        of its Mods directory. If supplied, dialog_languages restricts the Dialog used from both
        the original game and the report. Packaged hiding rules read only the game's
        Helper settings; callers may explicitly supply other rule declarations.
        Dialog read failures propagate unless on_error allows partial results.
        """
        game_dir = installation.game_dir
        directory = mods_dir(game_dir)
        if scan_report is not None:
            if not isinstance(scan_report, ModScanReport):
                raise TypeError('Catalog requires a content scan report from ModScanner.scan().')
            if Path(scan_report.mods_dir).resolve() != directory.resolve():
                raise ValueError('Mod scan report belongs to a different game directory.')
        elif not game_dir.is_dir():
            raise ValueError(f'Game directory does not exist: {game_dir!r}')

        info = installation.assembly_info
        if info is not None and not info.has_mod_loader:
            # Ignore leftover mods even in a previously scanned inventory.
            scan_report = None
        elif scan_report is None and directory.exists():
            scan_report = ModScanner(
                game_dir, dialog_languages=dialog_languages, on_error=on_scan_error
            ).scan(read_disabled_metadata=False)
        base = vanilla.load_dialogs(
            game_dir, mode='raw', languages=dialog_languages, on_error=on_error
        )
        return cls._from_inputs(
            scan_report.enabled_mods if scan_report is not None else (),
            builtin_versions=BuiltinVersions.from_assembly(info),
            loading_strategy=loading_strategy,
            vanilla_maps=vanilla.load_maps(game_dir),
            base=base,
            dialog_languages=dialog_languages,
            map_hider_rules=map_hider_rules or MapHiderRules(game_dir),
        )

    @classmethod
    def _from_inputs(
        cls,
        mods: Sequence[ModSnapshot],
        *,
        builtin_versions: BuiltinVersions = BuiltinVersions(),
        loading_strategy: LoadingStrategy | None = None,
        vanilla_maps: Iterable[Map] = (),
        base: dialog.DialogDefinitions | None = None,
        dialog_languages: Collection[str] | None = None,
        map_hider_rules: MapHiderRules | None = None,
    ) -> Self:
        """Assemble a catalog from read inputs without performing a second scan."""
        loaded = resolve_mod_loading(
            mods, builtin_versions=builtin_versions, strategy=loading_strategy
        )
        merged = _merge_mod_content(loaded.mods, base, dialog_languages)
        hiders = None if map_hider_rules is None else map_hider_rules.resolve(loaded.metadata)
        visible_maps, hidden_maps = _split_hidden_maps(merged, hiders)
        collab_ids = frozenset(
            mod.collab_id
            for mod in loaded.mods
            if COLLAB_UTILS2 in loaded.metadata and mod.collab_id is not None
        )
        camps, hidden_camps = _assemble_campaign_groups(visible_maps, hidden_maps, collab_ids)
        vanilla_levels = levels.assemble_vanilla_levels(vanilla_maps)
        issues: list[CatalogIssue] = list(loaded.issues)
        if hiders is not None:
            issues.extend(hiders.issues)
        if (issue := _reserved_campaign_issue(camps, vanilla_levels)) is not None:
            issues.append(issue)
        if vanilla_levels:
            camps.insert(0, VanillaCampaign(content.MAPS_DIR, tuple(vanilla_levels)))
        return cls(
            campaigns=tuple(camps),
            hidden_campaigns=tuple(hidden_camps),
            overrides=merged.overrides,
            loaded_mods=merged.loaded_mods,
            unloaded_mods=tuple(mod for mod in mods if mod.mod not in merged.loaded_mods),
            dialogs=merged.dialogs,
            issues=tuple(issues),
        )


@dataclass
class _MergedModContent:
    maps: tuple[ModMap, ...]
    overrides: tuple[MapOverride, ...]
    dialogs: dialog.Catalog
    loaded_mods: Mapping[LocalMod, ModSnapshot]


def _merge_mod_content(
    mods: Sequence[ModSnapshot],
    base: dialog.DialogDefinitions | None,
    dialog_languages: Collection[str] | None,
) -> _MergedModContent:
    """Merge Dialog and replace map assets in resolved content-crawl order."""
    sources = [dialog.Catalog.from_raw(base)] if base is not None else []
    for mod in mods:
        raw = mod.dialogs
        if dialog_languages is not None:
            raw = {lang: entries for lang, entries in raw.items() if lang in dialog_languages}
        if raw:
            sources.append(dialog.Catalog.from_raw(raw))
    dialogs = dialog.Catalog.merge(sources)
    loaded_mods = frozendict(
        (snapshot.mod, snapshot)  # pyright: ignore[reportCallIssue]
        for snapshot in mods
    )
    active_maps: dict[content.ContentPath, ModMap] = {}
    overrides: list[MapOverride] = []
    for snapshot in mods:
        for path in snapshot.map_files:
            map_file = ModMap(path, snapshot.mod)
            if (previous := active_maps.get(path)) is not None:
                overrides.append(MapOverride(path, previous, map_file))
            active_maps[path] = map_file
    return _MergedModContent(tuple(active_maps.values()), tuple(overrides), dialogs, loaded_mods)


def _split_hidden_maps(
    merged: _MergedModContent, map_hiders: MapHiderResolution | None
) -> tuple[list[Map], list[Map]]:
    """Separate visible and hidden assets using only confirmed Helper rules."""
    # Everest assigns a mod's assets to the first manifest entry
    # when it creates ``ModContent``.
    visible_maps: list[Map] = []
    hidden_maps: list[Map] = []
    for map_file in merged.maps:
        mod = merged.loaded_mods[map_file.mod]
        is_hidden = map_hiders is not None and map_hiders.hides(
            source=mod.primary.name,
            map_file=map_file.file_path,
        )
        if is_hidden:
            hidden_maps.append(map_file)
        else:
            visible_maps.append(map_file)
    return visible_maps, hidden_maps


def _assemble_campaign_groups(
    visible_maps: Iterable[Map],
    hidden_maps: Iterable[Map],
    collab_ids: AbstractSet[str],
) -> tuple[list[Campaign], list[Campaign]]:
    """Group Mod maps and separate Collab subcampaigns from their lobby collection."""
    grouped = _group_campaigns(levels.assemble_mod_levels(visible_maps))
    campaigns, hidden_collab_campaigns = _split_collab_campaigns(
        _mark_campaign_lobby_maps(campaign, collab_ids) for campaign in grouped
    )
    hidden_campaigns = _group_campaigns(levels.assemble_mod_levels(hidden_maps))
    hidden_campaigns.extend(hidden_collab_campaigns)
    hidden_campaigns.sort(key=lambda campaign: campaign.directory.as_posix().casefold())
    return campaigns, hidden_campaigns


def _reserved_campaign_issue(
    campaigns: Iterable[Campaign],
    vanilla_levels: Iterable[levels.Level],
) -> ReservedCampaignIssue | None:
    """Identify Mod maps using the reserved vanilla LevelSet and colliding SIDs."""
    campaign = None
    for camp in campaigns:
        if isinstance(camp, ModCampaign) and camp.uses_vanilla_campaign:
            campaign = camp
            break

    if campaign is None:
        return None

    vanilla_sids = {level.sid for level in vanilla_levels}
    conflicting_sids = sorted(
        {level.sid for level in campaign.levels} & vanilla_sids,
        key=str.casefold,
    )
    return ReservedCampaignIssue(campaign, tuple(conflicting_sids))


def _group_campaigns(level_items: Iterable[levels.Level]) -> list[Campaign]:
    """Group final Levels by their exact Everest Level Set directory."""
    grouped: dict[content.ContentPath, list[levels.Level]] = {}
    for level in level_items:
        directory = level[levels.LevelSide.A].campaign_dir
        grouped.setdefault(directory, []).append(level)
    return [
        ModCampaign(
            directory=directory,
            levels=tuple(campaign_levels),
        )
        for directory, campaign_levels in sorted(
            grouped.items(), key=lambda item: item[0].as_posix().casefold()
        )
    ]


def _mark_campaign_lobby_maps(campaign: Campaign, collab_ids: AbstractSet[str]) -> Campaign:
    path = campaign.directory
    collab_id = path.parts[1] if len(path.parts) > 2 and path.parts[1] in collab_ids else None
    if collab_id is None:
        return campaign
    campaign_type = (
        CollabHubCampaign
        if path == content.MAPS_DIR / collab_id / '0-Lobbies'
        else CollabSubCampaign
    )
    return campaign_type(
        directory=campaign.directory,
        levels=tuple(
            replace(level, is_lobby=True) if collab.is_lobby_sid(level.sid, (collab_id,)) else level
            for level in campaign.levels
        ),
        collab_id=collab_id,
    )


def _split_collab_campaigns(
    campaigns: Iterable[Campaign],
) -> tuple[list[Campaign], list[Campaign]]:
    """Keep only each Collab's 0-Lobbies level set in the normal collection."""
    visible_campaigns: list[Campaign] = []
    hidden_campaigns: list[Campaign] = []
    for campaign in campaigns:
        if isinstance(campaign, CollabSubCampaign):
            hidden_campaigns.append(campaign)
        else:
            visible_campaigns.append(campaign)
    return visible_campaigns, hidden_campaigns


def resolve_campaign_refs(
    campaigns: Mapping[str, Campaign],
    campaign_refs: Iterable[str],
) -> tuple[list[Campaign], list[str]]:
    """Resolve exact references, returning matched campaigns and missing raw references."""
    resolved: list[Campaign] = []
    missing: list[str] = []
    seen: set[str] = set()
    for campaign_ref in campaign_refs:
        directory = f'{content.MAPS_DIR}/{campaign_ref}'
        campaign = campaigns.get(directory)
        if campaign is None:
            missing.append(campaign_ref)
        elif directory not in seen:
            seen.add(directory)
            resolved.append(campaign)
    return resolved, missing
