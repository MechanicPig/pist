"""Final Dialog lookup, preference and fallback independent of domain model methods."""

import pytest
from collex import CaseFoldDict, CaseFoldMapping, FrozenCaseFoldDict, MappingProxy

from berries.game import dialog
from berries.game.campaigns import (
    CollabHubCampaign,
    CollabSubCampaign,
    ModCampaign,
    VanillaCampaign,
)
from berries.game.content import ContentPath
from berries.game.localizer import (
    Localizer,
    default_campaign_name,
    default_map_name,
    select_translation,
)
from test_support.map_factory import make_level_side


@pytest.mark.parametrize(
    ('path', 'name'),
    [
        ('Maps/Author/Pack Name/Map.bin', '{Author_Pack_Name_Map}'),
        ('Maps/Ferret/MicroMountain/map.bin', '{Ferret_MicroMountain_map}'),
        ('Maps/Ezel/7CC.bin', '{Ezel_7CC}'),
        ('Maps/RootMap.bin', '{RootMap}'),
        ('Maps/Pack/Map!.bin', '<INVALID> {Pack_Map!}'),
    ],
)
def test_default_map_name_uses_the_virtual_path(path: str, name: str) -> None:
    assert default_map_name(ContentPath(path)) == name


@pytest.mark.parametrize(
    ('file', 'expected'),
    [
        ('My-Map', '{Pack_My_Map}'),
        ('Map!', '<INVALID> {Pack_Map!}'),
        ('地图', '<INVALID> {Pack_地图}'),
    ],
)
def test_level_name_marks_missing_dialog_only(file: str, expected: str) -> None:
    level, _ = make_level_side(file_path=f'Maps/Pack/{file}.bin')
    assert Localizer({}).level_name(level) is None
    assert Localizer.level_fallback(level) == expected
    assert Localizer({}).level_name(level, fallback=True) == expected
    assert (
        Localizer({'en': CaseFoldDict({level.dialog_key: ''})}, 'zh-cn').level_name(
            level, fallback=True
        )
        == ''
    )


def test_unicode_definition_is_used_before_the_missing_id_check() -> None:
    level, _ = make_level_side(file_path='Maps/Pack/地图.bin')
    localizer = Localizer({'en': dialog.loads('Pack_地图=中文标题')}, 'zh-cn')
    assert localizer.level_name(level, fallback=True) == '中文标题'
    assert Localizer({}).level_name(level, fallback=True) == '<INVALID> {Pack_地图}'


def test_default_campaign_name_rejects_paths_outside_maps() -> None:
    with pytest.raises(ValueError, match='Not a campaign directory'):
        default_campaign_name(ContentPath('Content/Maps/Author/Pack'))


@pytest.mark.parametrize(
    ('directory', 'name'),
    [
        ('Maps', '{levelset_}'),
        ('Maps/ModPack/Pack.Name+déjàÉtage!', 'Mod Pack_Pack.Name_déjà Étage!'),
    ],
)
def test_campaign_fallback_follows_everest(directory: str, name: str) -> None:
    path = ContentPath(directory)
    assert default_campaign_name(path) == name
    assert Localizer.campaign_fallback(ModCampaign(path, ())) == name


def test_read_only_dialog_inputs_accept_a_live_case_fold_mapping() -> None:
    entries = {'strasse': 'Road', 'empty': ''}

    class Labels(CaseFoldMapping[str]):
        @property
        def casefolded(self) -> MappingProxy[str, str]:
            return MappingProxy(entries)

    labels = Labels()
    localizer = Localizer({'en': labels})
    assert localizer.get('Straße') == 'Road'
    assert localizer.get('EMPTY', 'Fallback') == ''
    assert dialog.resolve('{+STRASSE}', labels) == 'Road'

    entries['strasse'] = 'Street'
    assert localizer.get('STRASSE') == 'Street'
    source = 'STRASSE=text\nTITLE={+STRASSE}'
    doc = dialog.compose(source)
    data = dialog.loads(source, mode='raw')
    dialog.rename_many(doc, labels)
    dialog.rename_many(data, labels)
    assert dialog.serialize(doc) == 'Street=text\nTITLE={+Street}'
    assert data == {'street': 'text', 'title': '{+Street}'}
    assert entries == {'strasse': 'Street', 'empty': ''}


def test_default_language_is_english_with_no_other_language_fallback() -> None:
    localizer = Localizer(
        {'ja': CaseFoldDict({'TEXT': 'Japanese'}), 'en': CaseFoldDict({'EMPTY': ''})}
    )
    assert localizer.lang == 'en'
    assert localizer.languages == ('en',)
    assert localizer.get('TEXT', 'Default') == 'Default'
    assert localizer.select({'ja': 'Japanese'}) is None
    assert localizer.get('EMPTY', 'Default') == ''
    japanese = Localizer(localizer.dialogs, 'ja')
    assert japanese.languages == ('ja', 'en')
    assert japanese.get('TEXT') == 'Japanese'
    assert japanese.get('EMPTY', 'Default') == ''


def test_campaign_types_derive_their_dialog_keys() -> None:
    mod = ModCampaign(ContentPath('Maps/Author/Pack'), ())
    vanilla = VanillaCampaign(ContentPath('Maps'), ())
    assert mod.dialog_key == 'Author_Pack'
    assert mod.dialog_keys == ('levelset_Author_Pack', 'Author_Pack')
    assert vanilla.dialog_key == 'Celeste'
    assert vanilla.dialog_keys == ('levelset_Celeste', 'Celeste')
    assert (
        CollabHubCampaign(
            ContentPath('Maps/Author/Collab/0-Lobbies'), (), collab_id='Author/Collab'
        ).dialog_key
        == 'Author_Collab_0_Lobbies'
    )
    assert (
        CollabSubCampaign(
            ContentPath('Maps/Author/Collab/1-Beginner'), (), collab_id='Author/Collab'
        ).dialog_key
        == 'Author_Collab_1_Beginner'
    )


@pytest.mark.parametrize('lang', ['zh-cn', 'en', 'ja', 'missing'])
@pytest.mark.parametrize('key', ['TEXT', 'EMPTY', 'OTHER', 'ABSENT'])
def test_direct_lookup_matches_translation_selection(lang: str, key: str) -> None:
    localizer = Localizer(
        {
            'ja': CaseFoldDict({'OTHER': 'Fallback', 'EMPTY': 'Not preferred'}),
            'en': CaseFoldDict({'TEXT': 'English', 'EMPTY': ''}),
            'zh-cn': CaseFoldDict({'TEXT': '中文'}),
        },
        lang,
    )
    expected = localizer.select(localizer.translations(key))
    assert localizer.get(key) == expected
    assert localizer.get(key, 'Default') == ('Default' if expected is None else expected)


def test_arbitrary_dialog_keys_use_shared_language_selection() -> None:
    localizer = Localizer(
        {
            'en': CaseFoldDict({'UI_PROMPT': 'Continue?', 'EMPTY': ''}),
            'zh-cn': FrozenCaseFoldDict({'UI_PROMPT': '继续？'}),
            'ja': CaseFoldDict({'OTHER_TEXT': '別の文章'}),
        },
        'zh-cn',
    )
    assert localizer.translations('ui_prompt') == {'en': 'Continue?', 'zh-cn': '继续？'}
    assert localizer.get('ui_prompt') == '继续？'
    assert localizer.get('OTHER_TEXT') is None
    assert localizer.translations('ABSENT') == {}
    assert localizer.get('ABSENT') is None
    assert localizer.get('ABSENT', 'Fallback') == 'Fallback'
    assert localizer.get('EMPTY', 'Fallback') == ''
    assert localizer.get('UI_PROMPT') == '继续？'


def test_campaign_name_queries_prefer_levelset_and_resolve_collab_hubs() -> None:
    entries = {
        'en': CaseFoldDict(
            {
                'Pack': 'Unprefixed',
                'LEVELSET_PACK': 'Prefixed',
                'levelset_Author_Collab_0_Lobbies': 'Collab',
            }
        )
    }
    localizer = Localizer(entries)
    campaign = ModCampaign(ContentPath('Maps/Pack'), ())
    missing = ModCampaign(ContentPath('Maps/Missing'), ())
    hub = CollabHubCampaign(
        ContentPath('Maps/Author/Collab/0-Lobbies'), (), collab_id='Author/Collab'
    )
    assert localizer.campaign_names(campaign) == {'en': 'Prefixed'}
    assert localizer.campaign_names(missing) == {}
    assert localizer.collab_names('Author/Collab') == {'en': 'Collab'}
    assert localizer.campaign_names(hub) == {'en': 'Collab'}
    assert localizer.campaign_name(hub) == 'Collab'
    assert localizer.campaign_name(missing) is None
    assert localizer.campaign_fallback(missing) == 'Missing'


def test_collab_name_uses_campaign_key_priority() -> None:
    localizer = Localizer(
        {
            'zh-cn': CaseFoldDict({'Author_Collab_0_Lobbies': 'Plain'}),
            'en': CaseFoldDict(
                {'levelset_Author_Collab_0_Lobbies': 'Collab', 'levelset_Empty_0_Lobbies': ''}
            ),
        },
        'zh-cn',
    )
    assert localizer.collab_name('Author/Collab') == 'Collab'
    assert localizer.collab_name('Empty') == ''
    assert localizer.collab_name('Missing') is None
    assert localizer.collab_name('Author/Collab', fallback=True) == 'Collab'
    assert localizer.collab_name('Empty', fallback=True) == ''


def test_missing_collab_and_hub_share_levelset_fallback() -> None:
    collab_id = 'Author/MyCollab'
    hub = CollabHubCampaign(ContentPath('Maps/Author/MyCollab/0-Lobbies'), (), collab_id=collab_id)
    localizer = Localizer({})
    expected = 'Author_My Collab_0_Lobbies'
    assert localizer.collab_names(collab_id) == localizer.campaign_names(hub) == {}
    assert localizer.collab_name(collab_id) is localizer.campaign_name(hub) is None
    assert localizer.collab_fallback(collab_id) == localizer.campaign_fallback(hub) == expected
    assert localizer.collab_name(collab_id, fallback=True) == expected
    assert localizer.campaign_name(hub, fallback=True) == expected


def test_language_preference_handles_missing_and_empty_translations() -> None:
    assert select_translation({'en': 'English'}, 'zh-cn') == 'English'
    assert select_translation({'ja': 'Japanese'}, 'zh-cn') is None
    assert select_translation({}, 'en') is None
    assert select_translation({'en': ''}, 'en') == ''
    level, _ = make_level_side(file_path='Maps/Pack/Map.bin')
    localizer = Localizer({'en': CaseFoldDict({level.dialog_key: ''})}, 'zh-cn')
    assert localizer.level_names(level) == {'en': ''}
    assert localizer.level_name(level) == ''
    assert localizer.select({'en': 'First'}) == 'First'
    assert localizer.select({'en': 'Second'}) == 'Second'


def test_queries_observe_mapping_updates_and_preserve_auxiliary_text() -> None:
    level, _ = make_level_side(file_path='Maps/Pack/Map.bin')
    entries = CaseFoldDict({level.dialog_key: 'Before', f'{level.dialog_key}_author': 'Author'})
    localizer = Localizer({'en': entries})
    assert localizer.level_name(level) == 'Before'
    assert localizer.translations(f'{level.dialog_key}_author') == {'en': 'Author'}
    entries[level.dialog_key] = 'After'
    assert localizer.level_name(level) == 'After'
    assert localizer.translations(f'{level.dialog_key}_missing') == {}


def test_campaign_uses_an_explicit_empty_translation() -> None:
    campaign = ModCampaign(ContentPath('Maps/Pack'), ())
    localizer = Localizer({'en': CaseFoldDict({'levelset_Pack': '', 'Pack': 'Unprefixed'})})
    assert localizer.campaign_name(campaign) == ''
    assert localizer.campaign_name(campaign, fallback=True) == ''
    assert localizer.campaign_names(campaign) == {'en': ''}


def test_campaign_in_maps_root_looks_up_only_the_uncategorized_key() -> None:
    campaign = ModCampaign(ContentPath('Maps'), ())
    localizer = Localizer(
        {
            'zh-cn': CaseFoldDict({'': 'Ignored'}),
            'en': CaseFoldDict({'levelset_': 'Uncategorized'}),
        },
        'zh-cn',
    )
    assert campaign.dialog_keys == ('levelset_',)
    assert localizer.campaign_name(campaign) == 'Uncategorized'
    assert localizer.campaign_names(campaign) == {'en': 'Uncategorized'}


@pytest.mark.parametrize(
    ('preferred', 'english', 'expected'),
    [
        (
            {'levelset_Pack': 'Preferred', 'Pack': 'Plain'},
            {'levelset_Pack': 'English'},
            'Preferred',
        ),
        ({'Pack': 'Plain'}, {'levelset_Pack': 'English'}, 'English'),
        ({'Pack': 'Plain'}, {'Pack': 'English'}, 'Plain'),
        ({}, {'Pack': 'English'}, 'English'),
    ],
)
def test_campaign_name_searches_both_languages_before_the_plain_key(
    preferred: dict[str, str], english: dict[str, str], expected: str
) -> None:
    campaign = ModCampaign(ContentPath('Maps/Pack'), ())
    localizer = Localizer(
        {
            'zh-cn': CaseFoldDict(preferred),
            'en': CaseFoldDict(english),
            'ja': CaseFoldDict({'Pack': 'Japanese'}),
        },
        'zh-cn',
    )
    assert localizer.campaign_name(campaign) == expected
    assert localizer.campaign_name(campaign, fallback=True) == expected
