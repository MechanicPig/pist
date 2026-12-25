"""Persisted Mod fields shared by main saves and Everest's backup files."""

from functools import partial
lazy from collections.abc import Set as AbstractSet
lazy from typing import Annotated, Self

from lxml import etree
lazy from pydantic import InstanceOf

from berries.model_behavior import FieldModel, PrivateAttr

from .codecs.xml import mods as mods_codec
from .codecs.xml.model import XmlModel, XmlReadContext
from .partition import ProgressPartition
from .progress.members.campaign_members import CampaignMembers
from .progress.members.level_index import LevelIndex, replacing_campaigns
from .progress.views import ModsProgressView
lazy from .codecs.xml import session as session_codec
lazy from .codecs.xml.model import Xml
lazy from .conflicts import CampaignConflictResolver, LevelConflictResolver
lazy from .progress.campaign import CampaignProgress
lazy from .progress.map_ref import MapRef
lazy from .progress.session import Session


class ModSaveData(XmlModel, FieldModel, elements=True, extra='forbid'):
    """Own Mod values; views and indexes are derived, not persisted state."""

    xml_tag = 'ModSaveData'

    safe_last_map_ref: Annotated[MapRef | None, Xml('LastArea_Safe')] = None
    safe_session: Annotated[
        Session | None,
        Xml(
            'CurrentSession_Safe',
            element_encoder=partial(session_codec.current_element, vanilla=False),
        ),
    ] = None
    vanilla_entry: Annotated[InstanceOf[CampaignProgress] | None, Xml(None)] = None

    _campaigns: InstanceOf[CampaignMembers] = PrivateAttr(
        alias='campaigns', default_factory=CampaignMembers
    )
    _recycled_campaigns: InstanceOf[CampaignMembers] = PrivateAttr(
        alias='recycled_campaigns',
        default_factory=partial(CampaignMembers, partition=ProgressPartition.RECYCLED),
    )
    _mods_view: ModsProgressView = PrivateAttr(compare=False, copy=False)
    _mod_flat_view: LevelIndex = PrivateAttr(compare=False, copy=False)
    _recycled_flat_view: LevelIndex = PrivateAttr(compare=False, copy=False)

    def model_post_init(self, _: object, /) -> None:
        for name, value, expected in (
            ('campaigns', self.campaigns, ProgressPartition.MODS),
            ('recycled_campaigns', self.recycled_campaigns, ProgressPartition.RECYCLED),
        ):
            if value.partition is not expected:
                raise ValueError(f'{name} requires the {expected.value} partition.')
        self._init_indexes()

    def _init_indexes(self) -> None:
        self._install_indexes(LevelIndex(self.campaigns))

    def _install_indexes(self, active: LevelIndex) -> None:
        self._mod_flat_view = active
        self._recycled_flat_view = LevelIndex(self.recycled_campaigns)
        self._mods_view = ModsProgressView(self)

    def model_post_copy(self) -> None:
        self._init_indexes()

    @classmethod
    def from_xml(
        cls,
        root: etree.Element,
        *,
        strict: bool = True,
        on_campaign_conflict: CampaignConflictResolver | None = None,
        on_level_conflict: LevelConflictResolver | None = None,
        path: str | None = None,
        attributes: AbstractSet[str] = frozenset(),
        children: AbstractSet[str] = frozenset(),
    ) -> Self:
        """Decode complete backup values, without retaining the input tree."""
        path = 'ModSaveData' if path is None else path
        fields, defaulted = cls._read_xml_fields(
            root,
            strict=strict,
            path=path,
            attributes=attributes,
            children=frozenset(mods_codec.FIELDS) | children,
        )
        fields.update(
            mods_codec.decode_campaigns(
                root,
                strict=strict,
                on_campaign_conflict=on_campaign_conflict,
                on_level_conflict=on_level_conflict,
                path=path,
            )
        )
        context = XmlReadContext.from_element(root, strict=strict, path=path)
        return cls._from_xml_fields(fields, defaulted, context)

    def _write_xml(self, root: etree.Element, *, exclude_unset: bool = False) -> None:
        output = etree.Element('ModSaveData')
        super()._write_xml(output, exclude_unset=exclude_unset)
        output.extend(mods_codec.encode_campaigns(self).values())
        root.extend(iter(output))

    @property
    def campaigns(self) -> CampaignMembers:
        return self._campaigns

    @property
    def recycled_campaigns(self) -> CampaignMembers:
        return self._recycled_campaigns

    @property
    def mods(self) -> ModsProgressView:
        return self._mods_view

    @property
    def flat_levels(self) -> LevelIndex:
        return self._mod_flat_view

    @property
    def recycled_flat_levels(self) -> LevelIndex:
        return self._recycled_flat_view

    def install_mod_progress(self, value: ModSaveData) -> None:
        """Install explicit prepared data after checking both partition indexes."""
        active_campaigns = value.campaigns
        recycled_campaigns = value.recycled_campaigns
        with replacing_campaigns(
            (self._mod_flat_view, active_campaigns),
            (self._recycled_flat_view, recycled_campaigns),
        ):
            self._campaigns = active_campaigns
            self._recycled_campaigns = recycled_campaigns
            self.safe_last_map_ref = value.safe_last_map_ref
            self.safe_session = value.safe_session
            self.vanilla_entry = value.vanilla_entry
