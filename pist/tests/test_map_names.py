"""Side-qualified names are application policy rather than Level localization."""

import asyncio

import pytest
from collex import CaseFoldDict

from berries.game.campaigns import ModCampaign, VanillaCampaign
from berries.game.content import ContentPath
from berries.game.dialog_keys import map_file_key
from berries.game.levels import LevelSide
from berries.game.localizer import Localizer
from berries.map_layout import MapEntrance, MapLayout
from berries.map_preview import MapPreview as PublicMapPreview
from pist import map_names
from pist.map_preview.server import MapPreview
from test_support.catalog import make_catalog
from test_support.map_factory import make_level_side
from test_support.mod_factory import make_scanned_mod
from test_support.preview import preview_request


def test_application_source_labels_use_mod_metadata_or_original_game_label() -> None:
    original, side = make_level_side(file_path='Maps/1-ForsakenCity.bin')
    mod = make_scanned_mod(
        path='Example.zip',
        metadata_name='Example',
        metadata_version='1.0.0',
    )
    custom, custom_side = make_level_side(file_path='Maps/Example/Map.bin', mod=mod.mod)
    assert map_names.source_name(original[side]) == '原版'
    assert map_names.source_name(custom[custom_side]) == 'Example.zip'
    assert map_names.source_name(custom[custom_side], make_catalog((mod,))) == 'Example'


@pytest.mark.parametrize('side', tuple(LevelSide))
def test_application_names_add_side_suffix_without_changing_dialog_values(side: LevelSide) -> None:
    level, _ = make_level_side(file_path='Maps/Example/Map.bin')
    dialogs = {
        'en': CaseFoldDict({'Example_Map': 'English'}),
        'zh-cn': CaseFoldDict({'Example_Map': '名称'}),
    }
    suffix = '' if side is LevelSide.A else f' {side.name}'
    assert map_names.localized_names(level, side, dialogs) == {
        'en': f'English{suffix}',
        'zh-cn': f'名称{suffix}',
    }
    assert map_names.display_name(level, side, dialogs, 'zh-cn') == f'名称{suffix}'
    assert map_names.display_name(level, side, {}, 'en') == f'Example_Map{suffix}'
    assert map_names.fallback_name(level, side) == f'Example_Map{suffix}'
    assert dialogs['en']['Example_Map'] == 'English'
    assert Localizer(dialogs).level_names(level)['en'] == 'English'


def test_application_campaign_labels_are_separate_from_public_localization() -> None:
    original = VanillaCampaign(ContentPath('Maps/Celeste'), ())
    ungrouped = ModCampaign(ContentPath('Maps'), ())
    collision = ModCampaign(ContentPath('Maps/Celeste'), ())
    localizer = Localizer({})
    assert localizer.campaign_name(original) is None
    assert localizer.campaign_fallback(original) == 'Celeste'
    assert localizer.campaign_fallback(collision) == 'Celeste'
    assert localizer.campaign_fallback(ungrouped) == '{levelset_}'
    assert map_names.campaign_name(original, {}, 'en') == '官图'
    assert map_names.campaign_name(ungrouped, {}, 'en') == '未分类'
    assert map_names.campaign_name(collision, {}, 'en') == 'Celeste（Mod）'
    assert (
        map_names.campaign_name(original, {'en': CaseFoldDict({'levelset_Celeste': ''})}, 'en')
        == '官图'
    )


@pytest.mark.parametrize('side', tuple(LevelSide))
@pytest.mark.parametrize('name', ['', 'English'])
def test_single_name_lookup_preserves_empty_side_formatting(side: LevelSide, name: str) -> None:
    level, _ = make_level_side(file_path='Maps/Example/Map.bin')
    dialogs = {'en': CaseFoldDict({level.dialog_key: name})}
    expected = map_names.side_name(name, side)
    assert map_names.display_name(level, side, dialogs, 'zh-cn') == expected


@pytest.mark.parametrize('preview_type', [PublicMapPreview, MapPreview])
@pytest.mark.parametrize('title', ['', 'Caller-provided title'])
def test_preview_uses_the_caller_title_verbatim(
    preview_type: type[PublicMapPreview | MapPreview], title: str
) -> None:
    level, side = make_level_side(file_path='Maps/Example/Target-B.bin')
    preview = preview_type(
        level[side],
        MapLayout(()),
        title=title,
        dialogs={
            'en': CaseFoldDict(
                {level.dialog_key: 'Base', map_file_key(level[side].file_path): 'Remix'}
            )
        },
    )

    response = asyncio.run(preview_request(preview, 'GET', 'state'))
    assert asyncio.run(response.json())['title'] == title


def test_application_preview_qualifies_side_labels_without_changing_public_preview() -> None:
    source, _ = make_level_side(file_path='Maps/Example/Source.bin')
    target, side = make_level_side(file_path='Maps/Example/Target-B.bin')
    layout = MapLayout((), (MapEntrance('start', target.sid, 8, 16, 32, 24),))
    dialogs = {'en': CaseFoldDict({target.dialog_key: 'Target'})}
    maps = {target.sid: (target, side)}
    public = PublicMapPreview(
        source[LevelSide.A], layout, title='Source', dialogs=dialogs, routable_maps=maps
    )
    personal = MapPreview(
        source[LevelSide.A], layout, title='Source', dialogs=dialogs, routable_maps=maps
    )

    async def entrances() -> None:
        public_response = await preview_request(public, 'GET', 'state')
        personal_response = await preview_request(personal, 'GET', 'state')
        public_entrance = (await public_response.json())['entrances'][0]
        personal_entrance = (await personal_response.json())['entrances'][0]
        assert public_entrance['targetTitle'] == 'Target'
        assert personal_entrance['targetTitle'] == 'Target B'
        assert public_entrance['targetSid'] == personal_entrance['targetSid'] == target.sid
        assert public_entrance.get('attrs') == personal_entrance.get('attrs')

    asyncio.run(entrances())
