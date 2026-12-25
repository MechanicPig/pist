"""Domain preparation with output preflights, independent of XML conversion."""

from copy import copy
lazy from collections.abc import Iterable, Mapping

from berries.game.saves.codecs import values as values_codec
from berries.game.saves.codecs.xml import campaign as campaign_codec, vanilla as vanilla_codec
from berries.game.saves.progress.views import VanillaProgressView
lazy from berries.game.levels import LevelSide
lazy from berries.game.saves.progress.campaign import CampaignProgress
lazy from berries.game.saves.progress.level import LevelProgress
lazy from berries.game.saves.progress.map import MapProgress
lazy from berries.game.saves.progress.views import AnyCampaignProgress


def campaign_for_edit(campaign: AnyCampaignProgress, *, edit_poem: bool) -> CampaignProgress:
    """Detach membership and only the metadata the caller will mutate in place."""
    if isinstance(campaign, VanillaProgressView):
        result = campaign.snapshot()
    else:
        result = copy(campaign)
        result.levels = campaign.levels.copy()
    if edit_poem:
        result.poem = campaign.poem.copy()
    return result


def prepare_level(
    level: LevelProgress,
    *,
    sides: Iterable[LevelSide],
    counter_origins: Mapping[LevelSide, MapProgress | None] | None = None,
) -> None:
    """Validate selected Maps and adjust counters on values the caller already detached.

    A newly created target Map starts with an empty collection counter, not a copy
    of the donor's historical count offset. Replacements retain the target offset.
    """
    level.validate_output(sides=sides)
    if counter_origins is None:
        return
    for side, origin in counter_origins.items():
        progress = level.maps[side]
        offset = 0 if origin is None else origin.berry_offset()
        progress.total_strawberries = values_codec.parse_count(offset + len(progress.strawberries))


def prepare_campaign(campaign: CampaignProgress, *, whole_campaign: bool) -> None:
    """Validate the candidate metadata and the invariants of a whole replacement."""
    if whole_campaign:
        campaign.require_known_levels()
        if campaign.name == 'Celeste':
            vanilla_codec.validate_progress_output(campaign)
    fields = campaign_codec.metadata_fields(campaign)
    campaign.unlocked_levels = fields.unlocked_levels
    campaign.total_strawberries = fields.total_strawberries
    campaign.poem = fields.poem
