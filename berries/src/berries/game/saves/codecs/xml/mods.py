"""Mod progress protocol names, encoding and Celeste entry constraints."""

import operator as op
from copy import copy
from typing import TypedDict
lazy from collections.abc import Mapping

from collex import KeyedDict
from lxml import etree

from berries.game.saves.conflicts import (
    LevelConflictContext,
    resolve_campaign,
    validate_level_result,
)
from berries.game.saves.errors import BadProgressSave
from berries.game.saves.partition import ProgressPartition
from berries.game.saves.progress.campaign import CampaignProgress
from berries.game.saves.progress.level import campaign_name
from berries.game.saves.progress.members.campaign_members import CampaignMembers
lazy from berries.game.saves.conflicts import CampaignConflictResolver, LevelConflictResolver
lazy from berries.game.saves.mod_save_data import ModSaveData
lazy from berries.game.saves.progress.level import LevelProgress
lazy from berries.game.saves.progress.views import AnyCampaignProgress

from . import schema, tree as xml_tree

FIELDS = ('LevelSets', 'LevelSetRecycleBin', 'LastArea_Safe', 'CurrentSession_Safe')


def validate_vanilla_entry(entry: CampaignProgress) -> None:
    """Require the native Celeste entry identity and empty progress lists."""
    if entry.name != 'Celeste':
        raise BadProgressSave('Vanilla entry must be named Celeste.')
    if entry.levels or entry.unresolved_levels:
        raise BadProgressSave('Normal Celeste entry requires empty Areas.')
    if entry.poem:
        raise BadProgressSave('Normal Celeste entry requires empty Poem.')


def encode_campaigns(
    progress: ModSaveData,
    *,
    vanilla: AnyCampaignProgress | None = None,
) -> dict[str, etree.Element]:
    """Build fresh Campaign partition elements from the owning data model."""
    fields: dict[str, etree.Element] = {}
    for name, collection, entry in (
        ('LevelSets', progress.campaigns, progress.vanilla_entry),
        ('LevelSetRecycleBin', progress.recycled_campaigns, None),
    ):
        if name == 'LevelSets' and collection.get('Celeste') is not None:
            raise ValueError('Celeste progress belongs to MainSave.vanilla, not Mod campaigns.')
        collection.validate_ownership()
        group = etree.Element(name)
        if entry is not None:
            try:
                validate_vanilla_entry(entry)
            except BadProgressSave as error:
                error.add_note(f'While writing {name}.Celeste.')
                raise
            if vanilla is not None:
                entry = copy(entry)
                entry.unlocked_levels = vanilla.unlocked_levels
                entry.total_strawberries = vanilla.total_strawberries
            node = entry.to_xml()
            group.append(node)
        for campaign in collection.values():
            group.append(campaign.to_xml())
        fields[name] = group
    return fields


class CampaignFields(TypedDict):
    """Decoded constructor inputs, without temporary model views or indexes."""

    campaigns: CampaignMembers
    recycled_campaigns: CampaignMembers
    vanilla_entry: CampaignProgress | None


def decode_campaigns(
    root: etree.Element,
    *,
    strict: bool = True,
    on_campaign_conflict: CampaignConflictResolver | None = None,
    on_level_conflict: LevelConflictResolver | None = None,
    vanilla: CampaignProgress | None = None,
    path: str | None = None,
) -> CampaignFields:
    """Decode partitions and resolve membership before root indexes are built."""
    path = str(root.tag) if path is None else path
    vanilla_entry = None
    active: KeyedDict[str, CampaignProgress] = KeyedDict(key=op.attrgetter('name'))
    recycled: KeyedDict[str, CampaignProgress] = KeyedDict(key=op.attrgetter('name'))
    for name, collection in (('LevelSets', active), ('LevelSetRecycleBin', recycled)):
        partition = ProgressPartition.MODS if name == 'LevelSets' else ProgressPartition.RECYCLED
        group = xml_tree.child(root, name)
        members = schema.members(group, 'LevelSetStats', path=f'{path}.{name}')
        for i, node in enumerate(members):
            member_path = f'{path}.{name}[{i}]'
            campaign = CampaignProgress.from_xml(
                node,
                strict=strict,
                on_conflict=on_level_conflict,
                partition=partition,
                path=member_path,
            )
            is_vanilla = campaign.name == 'Celeste' and partition is ProgressPartition.MODS
            if is_vanilla and strict:
                try:
                    validate_vanilla_entry(campaign)
                except BadProgressSave as error:
                    error.add_note(f'While reading {member_path}.')
                    raise
            previous = vanilla_entry if is_vanilla else collection.get(campaign.name)
            if previous is not None:
                campaign = resolve_campaign(
                    previous,
                    campaign,
                    on_conflict=on_campaign_conflict,
                    strict=strict,
                    partition=partition,
                )
            if is_vanilla:
                vanilla_entry = campaign
            elif previous is not None:
                collection.replace(campaign)
            else:
                collection.add(campaign)
    _resolve_level_members(
        active if vanilla is None else {'Celeste': vanilla, **active},
        strict=strict,
        on_level_conflict=on_level_conflict,
        partition=ProgressPartition.MODS,
        vanilla=vanilla,
    )
    _resolve_level_members(
        recycled,
        strict=strict,
        on_level_conflict=on_level_conflict,
        partition=ProgressPartition.RECYCLED,
    )
    return {
        'campaigns': CampaignMembers._from_decoded(active.values()),  # noqa: SLF001
        'recycled_campaigns': CampaignMembers._from_decoded(  # noqa: SLF001
            recycled.values(), partition=ProgressPartition.RECYCLED
        ),
        'vanilla_entry': vanilla_entry,
    }


def _resolve_level_members(
    campaigns: Mapping[str, CampaignProgress],
    *,
    strict: bool,
    on_level_conflict: LevelConflictResolver | None,
    partition: ProgressPartition,
    vanilla: CampaignProgress | None = None,
) -> None:
    """Resolve loaded SIDs in a name-indexed partition, then install conflicts.

    Campaign names have already been resolved by the loader. Callbacks may
    select or merge progress values, but must not change collection membership
    during this scan. Unique, misplaced values remain available for lenient
    inspection; only conflicted SIDs are installed into their correct parent.
    """
    seen: dict[str, tuple[CampaignProgress, LevelProgress]] = {}
    conflicted_sids: set[str] = set()
    for campaign in campaigns.values():
        for level in campaign.levels.values():
            old = seen.get(level.sid)
            if old is None:
                seen[level.sid] = campaign, level
                continue
            owner, previous = old
            old_partition = ProgressPartition.VANILLA if owner is vanilla else partition
            new_partition = ProgressPartition.VANILLA if campaign is vanilla else partition
            if strict or on_level_conflict is None:
                raise BadProgressSave(
                    f'Duplicate level progress for {level.sid!r}: '
                    f'{old_partition} campaign {owner.name!r} and '
                    f'{new_partition} campaign {campaign.name!r}.'
                )
            chosen = on_level_conflict(
                LevelConflictContext(previous, old_partition, owner),
                LevelConflictContext(level, new_partition, campaign),
            )
            validate_level_result(previous, chosen)
            dest = campaigns.get(campaign_name(level.sid))
            if dest is None:
                raise BadProgressSave('A resolved Level must be stored in its own campaign.')
            seen[level.sid] = dest, chosen
            conflicted_sids.add(level.sid)
    # Installing into a later campaign while still reading it can overwrite an
    # unread candidate or process a merged result twice. Install after the scan.
    for campaign in campaigns.values():
        for sid in tuple(campaign.levels):
            if sid in conflicted_sids and seen[sid][0] is not campaign:
                del campaign.levels[sid]
    for sid, (owner, chosen) in seen.items():
        if sid in conflicted_sids:
            owner.levels.add(chosen)
