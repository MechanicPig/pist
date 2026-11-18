"""Coordinate membership and SID indexes within a save partition."""

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from berries.game.saves.errors import BadProgressSave

if TYPE_CHECKING:
    from .campaign_members import CampaignMembers
    from .level_members import LevelMembers


class CampaignOwner(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def levels(self) -> LevelMembers: ...


type _LevelBinding = tuple[LevelMembers, CampaignOwner]


@dataclass
class IndexDelta:
    """A preflighted change, retaining only affected entries and registrations."""

    removed: Collection[str] = ()
    levels: Mapping[str, LevelMembers] = field(default_factory=dict)
    detached: Collection[LevelMembers] = ()
    attached: Collection[LevelMembers] = ()


class LevelIndexState:
    """Index Mod Levels and coordinate uniqueness with optional vanilla members."""

    def __init__(self, campaigns: CampaignMembers, *, vanilla: CampaignOwner | None = None) -> None:
        self.data: dict[str, LevelMembers] = {}
        self.campaigns = campaigns
        self._vanilla = vanilla
        self.install(campaigns, self.prepare(campaigns))
        if vanilla is not None:
            vanilla.levels._states.add(self)  # noqa: SLF001

    @property
    def vanilla(self) -> CampaignOwner | None:
        return self._vanilla

    def prepare_campaign_add(self, values: Iterable[CampaignOwner]) -> IndexDelta:
        detached: list[_LevelBinding] = []
        attached: list[_LevelBinding] = []
        for value in values:
            if (old := self.campaigns.get(value.name)) is not None:
                detached.append((old.levels, old))
            attached.append((value.levels, value))

        return self._prepare_members_change(detached, attached)

    def prepare_campaign_removal(self, names: Iterable[str]) -> IndexDelta:
        detached = [self.campaigns[name].levels for name in names]
        return IndexDelta(
            removed=[sid for members in detached for sid in members], detached=detached
        )

    def prepare_level_add(self, members: LevelMembers, sid: str) -> IndexDelta:
        old = self.data.get(sid)
        vanilla = self._vanilla
        if (old is not None and old is not members) or (
            vanilla is not None and vanilla.levels is not members and sid in vanilla.levels
        ):
            raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
        if old is members or (vanilla is not None and members is vanilla.levels):
            return IndexDelta()
        return IndexDelta(levels={sid: members})

    def prepare_level_removal(self, members: LevelMembers, removed: Collection[str]) -> IndexDelta:
        """Prepare removal of SIDs owned by the attached members."""
        vanilla = self._vanilla
        if vanilla is not None and members is vanilla.levels:
            return IndexDelta()
        return IndexDelta(removed=removed)

    def _prepare_members_change(
        self, detached: Collection[_LevelBinding], attached: Collection[_LevelBinding]
    ) -> IndexDelta:
        removed = {sid for members, _ in detached for sid in members}
        levels: dict[str, LevelMembers] = {}
        seen: set[str] = set()
        for members, campaign in attached:
            for sid in members:
                occupied = sid in self.data or (
                    self._vanilla is not None and sid in self._vanilla.levels
                )
                if sid in seen or (occupied and sid not in removed):
                    raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
                seen.add(sid)
                if campaign is not self._vanilla:
                    levels[sid] = members

        removed = [
            sid
            for members, campaign in detached
            if campaign is not self._vanilla
            for sid in members
        ]

        return IndexDelta(
            removed=removed,
            levels=levels,
            detached=[members for members, _ in detached],
            attached=[members for members, _ in attached],
        )

    def prepare(self, campaigns: CampaignMembers) -> dict[str, LevelMembers]:
        levels: dict[str, LevelMembers] = {}
        for campaign in campaigns.values():
            members = campaign.levels
            for sid in members:
                if sid in levels or (self._vanilla is not None and sid in self._vanilla.levels):
                    raise BadProgressSave(f'Duplicate progress SID {sid!r}.')
                levels[sid] = members
        return levels

    def prepare_rebind(self, owner: CampaignOwner, replacement: LevelMembers) -> IndexDelta:
        # A shallow campaign copy can share members without belonging to this index.
        if owner is not self._vanilla and owner is not self.campaigns.get(owner.name):
            return IndexDelta()
        return self._prepare_members_change(((owner.levels, owner),), ((replacement, owner),))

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
                self.data.pop(sid, None)  # pyright: ignore[reportUnusedCallResult]
        self.data.update(update.levels)
        for members in update.detached:
            members._states.discard(self)  # noqa: SLF001
        for members in update.attached:
            members._states.add(self)  # noqa: SLF001
