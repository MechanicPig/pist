"""Pist's map, campaign and source labels for records, browsing and previews."""

from berries.game.campaigns import ModCampaign, VanillaCampaign
from berries.game.content import MAPS_DIR
from berries.game.levels import LevelSide
from berries.game.localizer import Localizer
from berries.game.maps import ModMap
lazy from berries.game.campaigns import Campaign, CampaignCatalog
lazy from berries.game.levels import Level
lazy from berries.game.localizer import LocalizedDialogs
lazy from berries.game.maps import Map


def source_name(map_file: Map, catalog: CampaignCatalog | None = None) -> str:
    """Prefer this catalog's metadata, falling back to the mod filename without I/O."""
    if not isinstance(map_file, ModMap):
        return '原版'
    if catalog is not None and (snapshot := catalog.mod_for(map_file)) is not None:
        return snapshot.primary.name
    return map_file.mod.filename


def side_name(name: str, side: LevelSide) -> str:
    """Keep A-side names unchanged and append the B/C side to application names."""
    return name if side is LevelSide.A else f'{name} {side.name}'


def display_name(
    level: Level,
    side: LevelSide,
    dialogs: LocalizedDialogs,
    lang: str,
) -> str:
    """Resolve a side-qualified name using the caller's language preference."""
    return side_name(Localizer(dialogs, lang).level_name(level, fallback=True), side)


def english_name(level: Level, side: LevelSide, dialogs: LocalizedDialogs, lang: str) -> str | None:
    """Return an actual English translation when it differs from the chosen title."""
    if lang == 'en':
        return None
    english = Localizer(dialogs, 'en').level_name(level)
    if english is None or english == Localizer(dialogs, lang).level_name(level):
        return None
    return side_name(english, side)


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
