"""Pist's map, campaign and source labels for records, browsing and previews."""

from berries.game.campaigns import Campaign, CampaignCatalog, ModCampaign, VanillaCampaign
from berries.game.content import MAPS_DIR
from berries.game.levels import Level, LevelSide
from berries.game.localizer import LocalizedDialogs, Localizer, Translations
from berries.game.maps import Map, ModMap


def source_name(map_file: Map, catalog: CampaignCatalog | None = None) -> str:
    """Prefer this catalog's metadata, falling back to the package filename without I/O."""
    if not isinstance(map_file, ModMap):
        return '原版'
    if catalog is not None and (snapshot := catalog.mod_for(map_file)) is not None:
        return snapshot.metadata_name
    return map_file.mod.filename


def side_name(name: str, side: LevelSide) -> str:
    """Keep A-side names unchanged and append the B/C side to application names."""
    return name if side is LevelSide.A else f'{name} {side.name}'


def localized_names(level: Level, side: LevelSide, dialogs: LocalizedDialogs) -> Translations:
    """Return localized map names with Pist's side suffix convention."""
    return {
        lang: side_name(name, side) for lang, name in Localizer(dialogs).level_names(level).items()
    }


def fallback_name(level: Level, side: LevelSide) -> str:
    """Return a side-qualified fallback for an assembled map."""
    return side_name(Localizer.level_fallback(level), side)


def display_name(
    level: Level,
    side: LevelSide,
    dialogs: LocalizedDialogs,
    lang: str,
) -> str:
    """Resolve a side-qualified name using the caller's language preference."""
    name = Localizer(dialogs, lang).level_name(level)
    return fallback_name(level, side) if name is None else side_name(name, side)


def campaign_fallback(campaign: Campaign) -> str:
    """Return Pist's original-game and ungrouped labels, or the neutral path fallback."""
    if isinstance(campaign, VanillaCampaign):
        return '官图'
    if campaign.directory == MAPS_DIR:
        return '未分类'
    return Localizer.campaign_fallback(campaign)


def campaign_name(campaign: Campaign, dialogs: LocalizedDialogs, lang: str) -> str:
    """Resolve a campaign name with Pist's labels and reserved-LevelSet disambiguation."""
    localizer = Localizer(dialogs, lang)
    name = localizer.campaign_name(campaign)
    if not name:
        name = campaign_fallback(campaign)
    return (
        f'{name}（Mod）'
        if isinstance(campaign, ModCampaign) and campaign.uses_vanilla_campaign
        else name
    )
