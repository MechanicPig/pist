"""Coordinate membership and SID indexes within a save partition."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

from berries.game.saves.errors import BadProgressSave

if TYPE_CHECKING:
    from berries.game.saves.progress.campaign import CampaignProgress
    from berries.game.saves.progress.views import VanillaProgressView

    from .campaign_members import CampaignMembers
    from .level_members import LevelMembers


@dataclass
class IndexDelta:
    """A preflighted change, retaining only affected entries and registrations."""

    removed: Collection[str] = ()
    levels: Mapping[str, LevelMembers] = frozendict()
    detached: Collection[LevelMembers] = ()
    attached: Collection[LevelMembers] = ()


class LevelIndexState:
    """Index the levels owned by one collection of Mod campaigns."""

    def __init__(self, campaigns: CampaignMembers) -> None:
        self.data: dict[str, LevelMembers] = {}
        self.campaigns = campaigns
        self.install(campaigns, self.prepare(campaigns))

    def prepare_campaign_add(self, values: Iterable[CampaignProgress]) -> IndexDelta:
        detached: list[LevelMembers] = []
        attached: list[LevelMembers] = []
        for value in values:
            if (old := self.campaigns.get(value.name)) is not None:
                detached.append(old.levels)
            attached.append(value.levels)

        return self._prepare_members_change(detached, attached)

    def prepare_campaign_removal(self, names: Iterable[str]) -> IndexDelta:
        detached = [self.campaigns[name].levels for name in names]
        return IndexDelta(
            removed=[sid for members in detached for sid in members], detached=detached
        )

    def prepare_level_add(self, members: LevelMembers, sid: str) -> IndexDelta:
        old = self.data.get(sid)
        if (old is not None and old is not members) or self._sid_reserved(sid):
            raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
        if old is members:
            return IndexDelta()
        return IndexDelta(levels={sid: members})

    def prepare_level_removal(self, members: LevelMembers, removed: Collection[str]) -> IndexDelta:
        """Collect only index entries pointing to the members being edited."""
        return IndexDelta(removed=[sid for sid in removed if self.data.get(sid) is members])

    def _sid_reserved(self, sid: str) -> bool:
        """An independent Mod partition has no SIDs owned outside its index."""
        return False

    def _prepare_members_change(
        self, detached: Collection[LevelMembers], attached: Collection[LevelMembers]
    ) -> IndexDelta:
        removed = [sid for members in detached for sid in members]
        removed_sids = set(removed)
        levels: dict[str, LevelMembers] = {}
        for members in attached:
            for sid in members:
                if (
                    sid in levels
                    or self._sid_reserved(sid)
                    or (sid in self.data and sid not in removed_sids)
                ):
                    raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
                levels[sid] = members

        return IndexDelta(
            removed=removed,
            levels=levels,
            detached=detached,
            attached=attached,
        )

    def prepare(self, campaigns: CampaignMembers) -> dict[str, LevelMembers]:
        levels: dict[str, LevelMembers] = {}
        for campaign in campaigns.values():
            members = campaign.levels
            for sid in members:
                if sid in levels or self._sid_reserved(sid):
                    raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
                levels[sid] = members
        return levels

    def prepare_rebind(
        self, owner: CampaignProgress | VanillaProgressView, replacement: LevelMembers
    ) -> IndexDelta:
        # A shallow campaign copy can share members without belonging to this index.
        if owner is not self.campaigns.get(owner.name):
            return IndexDelta()
        return self._prepare_members_change((owner.levels,), (replacement,))

    def install(self, campaigns: CampaignMembers, index: dict[str, LevelMembers]) -> None:
        self.campaigns._states.discard(self)  # noqa: SLF001
        for campaign in self.campaigns.values():
            campaign.levels._states.discard(self)  # noqa: SLF001
        self.data = index
        self.campaigns = campaigns
        self.campaigns._states.add(self)  # noqa: SLF001
        for campaign in self.campaigns.values():
            campaign.levels._states.add(self)  # noqa: SLF001

    def install_delta(self, update: IndexDelta) -> None:
        for sid in update.removed:
            # Updating an existing SID in place preserves its position in the flat index.
            if sid not in update.levels:
                self.data.pop(sid, None)
        self.data.update(update.levels)
        for members in update.detached:
            members._states.discard(self)  # noqa: SLF001
        for members in update.attached:
            members._states.add(self)  # noqa: SLF001


class CombinedLevelIndexState(LevelIndexState):
    """Coordinate vanilla and active Mod SIDs without indexing vanilla twice."""

    def __init__(self, campaigns: CampaignMembers, vanilla: VanillaProgressView) -> None:
        self._vanilla = vanilla
        super().__init__(campaigns)
        vanilla.levels._states.add(self)  # noqa: SLF001

    @property
    def vanilla(self) -> VanillaProgressView:
        return self._vanilla

    def _sid_reserved(self, sid: str) -> bool:
        return sid in self._vanilla.levels

    def prepare_level_add(self, members: LevelMembers, sid: str) -> IndexDelta:
        if members is not self._vanilla.levels:
            return super().prepare_level_add(members, sid)
        if sid in self.data:
            raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
        return IndexDelta()

    def prepare_rebind(
        self, owner: CampaignProgress | VanillaProgressView, replacement: LevelMembers
    ) -> IndexDelta:
        if owner is not self._vanilla:
            return super().prepare_rebind(owner, replacement)
        for sid in replacement:
            if sid in self.data:
                raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
        return IndexDelta(detached=(owner.levels,), attached=(replacement,))
