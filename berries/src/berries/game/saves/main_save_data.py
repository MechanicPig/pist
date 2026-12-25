"""Main-save domain values and coordinated active/recycled SID indexes."""

from copy import deepcopy
lazy from collections.abc import Set as AbstractSet
lazy from typing import Annotated, Self

from lxml import etree
from pydantic import Field
lazy from pydantic import InstanceOf, StrictBool

from berries.game.duration import Duration
from berries.game.vanilla import VANILLA_SIDS
from berries.model_behavior import PrivateAttr
lazy from berries.game.levels import MapKey

from .codecs import values as values_codec
from .codecs.xml import mods as mods_codec, tree as xml_tree, vanilla as vanilla_codec
from .codecs.xml.model import XmlModel, XmlReadContext
from .errors import ProgressConflictError
from .mod_save_data import ModSaveData
from .progress.assists import Assists
from .progress.campaign import CampaignProgress
from .progress.map_ref import MapRef
from .progress.members.campaign_members import CampaignMembers
from .progress.members.level_index import CombinedLevelIndex
from .progress.members.level_members import LevelMembers, replacing_levels
from .progress.views import VanillaProgressView
lazy from .codecs.values import SaveBool, SaveCount
lazy from .codecs.xml import session as session_codec, summit_gems as gems_codec
lazy from .codecs.xml.fields import XmlText, XmlTimerDuration
lazy from .codecs.xml.model import Xml
lazy from .conflicts import CampaignConflictResolver, LevelConflictResolver
lazy from .progress.level import UnresolvedLevelProgress
lazy from .progress.session import Session
lazy from .progress.views import AnyCampaignProgress

_PROGRESS_FIELDS = frozenset((*vanilla_codec.FIELDS, *mods_codec.FIELDS, 'CurrentSession'))


class MainSaveData(ModSaveData, elements=True):
    """Editable domain values, live SID indexes and session coordination."""

    xml_tag = 'SaveData'

    name: Annotated[XmlText, Xml('Name', strict_required=True)] = 'Madeline'
    time_played: Annotated[XmlTimerDuration, Xml('Time', strict_required=True)] = Duration()
    deaths: Annotated[SaveCount, Xml('TotalDeaths', strict_required=True)] = 0
    total_goldenberries: Annotated[
        SaveCount, Xml('TotalGoldenStrawberries', strict_required=True)
    ] = 0
    assist_mode: Annotated[SaveBool, Xml('AssistMode', strict_required=True)] = False
    variant_mode: Annotated[SaveBool, Xml('VariantMode', strict_required=True)] = False
    cheat_mode: Annotated[SaveBool, Xml('CheatMode')] = False
    version: Annotated[XmlText | None, Xml('Version')] = None
    theo_sister_name: Annotated[XmlText | None, Xml('TheoSisterName')] = None
    total_jumps: Annotated[SaveCount, Xml('TotalJumps')] = 0
    total_wall_jumps: Annotated[SaveCount, Xml('TotalWallJumps')] = 0
    total_dashes: Annotated[SaveCount, Xml('TotalDashes')] = 0
    revealed_chapter9: Annotated[SaveBool, Xml('RevealedChapter9')] = False
    has_modded_save_data: Annotated[SaveBool, Xml('HasModdedSaveData')] = False
    assists: Annotated[Assists, Xml('Assists')] = Field(default_factory=Assists)
    flags: Annotated[set[XmlText], Xml('Flags/string')] = Field(default_factory=set)
    last_map_ref: Annotated[MapRef, Xml('LastArea')] = Field(default_factory=MapRef)
    last_save_text: Annotated[XmlText | None, Xml('LastSave', missing=None)] = Field(
        default='0001-01-01T00:00:00', frozen=True
    )

    summit_gems: Annotated[
        list[StrictBool] | None,
        Xml(
            'SummitGems', many=False, decoder=gems_codec.from_xml, element_encoder=gems_codec.to_xml
        ),
    ] = None
    unresolved_levels: Annotated[list[InstanceOf[UnresolvedLevelProgress]], Xml(None)] = Field(
        default_factory=list
    )
    unlocked_levels: Annotated[SaveCount, Xml(None)] = 0
    total_strawberries: Annotated[SaveCount, Xml(None)] = 0
    poem: Annotated[list[XmlText], Xml(None)] = Field(default_factory=list)
    vanilla_session: Annotated[
        Session | None,
        Xml(
            'CurrentSession',
            element_encoder=lambda session: session_codec.current_element(session, vanilla=True),
        ),
    ] = None
    _levels: InstanceOf[LevelMembers] = PrivateAttr(
        alias='levels', default_factory=LevelMembers.vanilla
    )
    _vanilla_view: VanillaProgressView = PrivateAttr(compare=False, copy=False)
    _flat_view: CombinedLevelIndex = PrivateAttr(compare=False, copy=False)

    @property
    def levels(self) -> LevelMembers:
        return self._levels

    @levels.setter
    def levels(self, replacement: LevelMembers) -> None:
        with replacing_levels((self.vanilla, replacement)):
            self._levels = replacement

    def model_post_init(self, context: object, /) -> None:
        if (
            isinstance(context, XmlReadContext)
            and context.strict
            and self.assist_mode
            and self.variant_mode
        ):
            raise ValueError('Normal main saves cannot enable both AssistMode and VariantMode.')
        super().model_post_init(context)

    def _init_indexes(self) -> None:
        if self._levels.name != 'Celeste':
            raise ValueError('Vanilla members must belong to Celeste.')
        self._vanilla_view = VanillaProgressView(self)
        self._flat_view = CombinedLevelIndex(self.campaigns, self.vanilla)
        self._install_indexes(self._flat_view.mods)

    @property
    def flat_levels(self) -> CombinedLevelIndex:
        return self._flat_view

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
        """Decode complete main-save values, including both session branches."""
        path = 'SaveData' if path is None else path
        fields, defaulted = cls._read_xml_fields(
            root,
            strict=strict,
            path=path,
            attributes=attributes,
            children=_PROGRESS_FIELDS | children,
        )
        vanilla = CampaignProgress.from_main_xml(
            root, strict=strict, on_conflict=on_level_conflict, path=path
        )
        mod_fields = mods_codec.decode_campaigns(
            root,
            strict=strict,
            on_campaign_conflict=on_campaign_conflict,
            on_level_conflict=on_level_conflict,
            vanilla=vanilla,
            path=path,
        )
        fields.update(mod_fields)
        fields.update(
            levels=vanilla.levels,
            unresolved_levels=vanilla.unresolved_levels,
            unlocked_levels=vanilla.unlocked_levels,
            total_strawberries=vanilla.total_strawberries,
            poem=vanilla.poem,
        )
        context = XmlReadContext.from_element(root, strict=strict, path=path)
        return cls._from_xml_fields(fields, defaulted, context)

    def _modded_save_data_for_output(self) -> bool:
        return values_codec.parse_bool(self.has_modded_save_data)

    def _xml_value(self, name: str) -> object:
        if name != 'vanilla_session':
            return super()._xml_value(name)
        other = self.vanilla_session
        selected = self.mods.session
        if (
            selected is not None
            and other is not None
            and (other.sid, other.side) == (selected.sid, selected.side)
            and (changed := list(selected.iter_changed_fields()))
        ):
            other = deepcopy(other)
            for field in changed:
                setattr(other, field, getattr(selected, field))
        return other

    def _write_xml(self, root: etree.Element, *, exclude_unset: bool = False) -> None:
        """Encode all modeled main-save data, without editing the domain values."""
        vanilla = vanilla_codec.encode_progress(self.vanilla)
        fields = mods_codec.encode_campaigns(self, vanilla=self.vanilla)
        # Scalar validation happens before the complete output is attached.
        output = etree.Element('SaveData')
        # This root coordinates its own complete layout, rather than emitting
        # the backup layout inherited from ModSaveData as well.
        XmlModel._write_xml(self, output, exclude_unset=exclude_unset)  # noqa: SLF001
        marker = xml_tree.child(output, 'HasModdedSaveData')
        has_modded_save_data = self._modded_save_data_for_output()
        if marker is None and has_modded_save_data:
            marker = etree.SubElement(output, 'HasModdedSaveData')
        if marker is not None:
            marker.text = str(has_modded_save_data).lower()
        output.extend(iter(vanilla))
        output.extend(fields.values())
        root.extend(iter(output))

    @staticmethod
    def install_campaigns(
        *changes: tuple[MainSaveData, AnyCampaignProgress],
    ) -> None:
        """Install prepared campaigns across roots after every root/index preflight.

        Each root receives one replacement of the same campaign. This only
        installs members and marks Mod edits; cumulative counters and
        companion documents belong to the calling operation's prepared values.
        Shared Mod membership slots cannot receive multiple requests, including
        identical candidates; separate vanilla root slots remain independent.
        """
        prepared = [
            (save, campaign.snapshot() if isinstance(campaign, VanillaProgressView) else campaign)
            for save, campaign in changes
        ]
        if len({id(save) for save, _ in changes}) != len(changes):
            raise ValueError('Each save may receive only one prepared campaign replacement.')
        if not prepared:
            return
        name = prepared[0][1].name
        if any(campaign.name != name for _, campaign in prepared):
            raise ValueError('Prepared replacements must have the same campaign name.')
        if name == 'Celeste':
            with replacing_levels(
                *((save.vanilla, campaign.levels) for save, campaign in prepared)
            ):
                for save, campaign in prepared:
                    save._levels = campaign.levels  # noqa: SLF001
                    save.unlocked_levels = campaign.unlocked_levels
                    save.total_strawberries = campaign.total_strawberries
                    save.poem = campaign.poem
                    save.unresolved_levels = campaign.unresolved_levels
            return

        if len({id(save.campaigns) for save, _ in prepared}) != len(prepared):
            raise ProgressConflictError(
                f'Multiple prepared replacements target the same campaign membership: {name!r}.'
            )
        for save, _ in prepared:
            for retained in save.campaigns.values():
                if retained.name != name:
                    save.campaigns.validate_member(retained)
            save.recycled_campaigns.validate_ownership()

        CampaignMembers.update_together(
            *((save.campaigns, campaign) for save, campaign in prepared)
        )
        for save, _ in prepared:
            save.has_modded_save_data = True

    @property
    def vanilla(self) -> VanillaProgressView:
        return self._vanilla_view

    def install_mod_progress(self, value: ModSaveData) -> None:
        super().install_mod_progress(value)
        self.has_modded_save_data = True

    @property
    def needs_mod_recovery(self) -> bool:
        return (
            not self.has_modded_save_data
            and len(self.campaigns) + (self.vanilla_entry is not None) <= 1
            and not self.recycled_campaigns
        )

    @property
    def last_map(self) -> MapKey | None:
        return self.last_map_ref.resolve_key(vanilla=True)

    @property
    def current_map(self) -> MapKey | None:
        if self.mods.has_session_data:
            return self.mods.current_map
        value = self.vanilla_session
        if value is None or not value.in_level:
            return None
        return value.sid, value.side

    @property
    def session(self) -> Session | None:
        if self.mods.has_session_data:
            return self.mods.session
        return self.vanilla_session

    @session.setter
    def session(self, value: Session | None) -> None:
        if value is None:
            self.vanilla_session = None
            self.mods.session = None
            return
        previous = self.session
        if value is previous:
            return
        identity = value.sid, value.side
        if previous is not None and (previous.sid, previous.side) == identity:
            if self.mods.has_session_data:
                legacy = self.vanilla_session
                if legacy is not None and (legacy.sid, legacy.side) == identity:
                    self.vanilla_session = deepcopy(value)
                self.mods.session = value
            else:
                self.vanilla_session = value
        else:
            legacy = deepcopy(value) if value.sid in VANILLA_SIDS else None
            self.mods.session = value
            self.vanilla_session = legacy
            self.has_modded_save_data = True
