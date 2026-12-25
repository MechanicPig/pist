"""Report the sources of a Dialog key without changing the installation."""

from cyclopts import App

from berries.game.dialog_sources import trace_dialog

from .output import show_info, show_rows
lazy from .arguments import GameDir, JsonOutput

app = App(name='dialog', version_flags=())


@app.command
def definitions(
    key: str,
    /,
    *,
    game_dir: GameDir,
    lang: str = 'en',
    include_disabled: bool = False,
    as_json: JsonOutput = False,
) -> int:
    """按覆盖顺序列出原版与 Mod 的定义，显示最终文本。

    用 path 和 line 定位定义，raw 为原文，value 为展开引用并清理显示命令后的文本。
    缺失时为 null，显式空文本为 ""。要追查引用，可再查询被引用的键。

    order 从原版的 0 开始，Mod 顺序见 berries mods load-order。最后生效的定义标为
    effective，此前的定义标为 overridden。已启用但未加载的 unloaded 和已禁用的
    disabled 没有序号，不参与覆盖。只追踪文本文件中的定义。

        berries dialog definitions THEO_SISTER_NAME --lang zh-cn --include-disabled

    Args:
        key: Dialog 键，忽略大小写。
        lang: 只查指定语言，默认英语，不回退到其他语言。
        include_disabled: 也列出禁用 Mod 中的定义。
    """
    trace = trace_dialog(game_dir, key, lang=lang, include_disabled=include_disabled)
    rows = [
        {
            'order': entry.order,
            'state': entry.state,
            'mod': entry.mod.filename if entry.mod is not None else None,
            'path': str(entry.path),
            'line': entry.line,
            'key': entry.key,
            'raw': entry.raw,
        }
        for entry in trace.definitions
    ]
    result = {'lang': lang, 'key': key, 'value': trace.value}
    if as_json:
        show_info({**result, 'definitions': rows}, as_json=True)
    else:
        show_rows(rows, as_json=False)
        show_info(result, as_json=False)
    return 0
