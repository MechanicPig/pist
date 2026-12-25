"""Resolve final SIDs and translated names using the same catalog as the library."""

import sys
lazy from collections.abc import Iterator
lazy from pathlib import Path

from berries.game.campaigns import CampaignCatalog, ModLoadingIssue, ReservedCampaignIssue
from berries.game.levels import LevelSide
from berries.game.localizer import Localizer
from berries.game.maps import ModMap, VanillaMap
lazy from berries.cli.output import Record
lazy from berries.game.maps import Map


def _catalog(game_dir: Path, languages: tuple[str, ...] = ()) -> CampaignCatalog:
    catalog = CampaignCatalog.from_game_dir(game_dir, dialog_languages=languages)
    for issue in catalog.issues:
        if isinstance(issue, ModLoadingIssue):
            message = (
                f'{issue.provider.filename} 的 {issue.provider.name} 未加载，可用 mods check 诊断'
            )
        elif isinstance(issue, ReservedCampaignIssue):
            message = f'{issue.campaign.directory} 使用了原版地图集名称'
        else:
            message = f'地图隐藏规则 {issue.rule.id} 读取失败 {issue.failure.path}'
        print(f'警告 {message}', file=sys.stderr)
    return catalog


def source_path(asset: Map) -> Path:
    if isinstance(asset, ModMap):
        return asset.mod.path
    assert isinstance(asset, VanillaMap)
    return asset.content_dir


def overrides(game_dir: Path) -> Iterator[Record]:
    """Yield every replacement, including intermediate sources in a longer chain."""
    for entry in _catalog(game_dir).overrides:
        yield {
            'map': entry.map_file.as_posix(),
            'previous': str(source_path(entry.previous)),
            'replacement': str(source_path(entry.replacement)),
        }


def find_map(game_dir: Path, sid: str, side: LevelSide) -> Map:
    catalog = _catalog(game_dir)
    matches = [
        level[side]
        for campaigns in (catalog.campaigns, catalog.hidden_campaigns)
        for campaign in campaigns
        for level in campaign.levels
        if level.sid == sid and level.map(side) is not None
    ]
    if not matches:
        raise ValueError(f'找不到地图 {sid!r} 的 {side.name} 面')
    if len(matches) > 1:
        raise ValueError(f'多个地图匹配 {sid!r} 的 {side.name} 面，请用文件路径指定')
    return matches[0]


def search(game_dir: Path, query: str, lang: str, side: LevelSide | None) -> Iterator[Record]:
    """Search all assembled maps, including hidden LevelSets and explicitly empty titles."""
    catalog = _catalog(game_dir, tuple(dict.fromkeys((lang, 'en', 'zh-cn'))))
    localizer = Localizer(catalog.dialogs, lang)
    needle = query.casefold()
    for hidden, campaigns in ((False, catalog.campaigns), (True, catalog.hidden_campaigns)):
        for campaign in campaigns:
            title = localizer.campaign_name(campaign, fallback=True)
            campaign_names = localizer.campaign_names(campaign)
            for level, mode in campaign.iter_sides():
                if side is not None and mode != side:
                    continue
                asset = level[mode]
                source = source_path(asset)
                snapshot = catalog.mod_for(asset)
                modules = snapshot.module_names if snapshot else []
                translations = localizer.level_names(level)
                name = localizer.level_name(level, fallback=True)
                ref = 'Celeste' if isinstance(asset, VanillaMap) else campaign.ref
                fields = [
                    level.sid,
                    name,
                    ref,
                    title,
                    source.name,
                    asset.file_path.as_posix(),
                    *translations.values(),
                    *campaign_names.values(),
                    *modules,
                ]
                if needle and not any(needle in value.casefold() for value in fields):
                    continue
                yield {
                    'sid': level.sid,
                    'side': mode.name,
                    'name': name,
                    'name_en': translations.get('en'),
                    'name_zh': translations.get('zh-cn'),
                    'campaign': ref,
                    'campaign_name': title,
                    'hidden': hidden,
                    'modules': modules,
                    'source': str(source),
                    'map': asset.file_path.as_posix(),
                }
