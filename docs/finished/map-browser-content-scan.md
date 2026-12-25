# 地图浏览启动的内容扫描

本机 Windows、CPython 3.15.2，按当前 Celeste 安装的黑名单和 `zh-cn` / `en` 语言配置运行 `pist maps browse`。基线源码为 `55f508f0`。前后各预热一次，再交错启动各六个新进程取中位数。每轮使用隔离的 Pist 数据目录、相同存档和 Textual 120×45 无头首屏，使用已预热的系统文件缓存。

| 阶段 | 基线 | 调整后 |
| --- | ---: | ---: |
| Mod 扫描 | 1,066.5 ms | 351.5 ms |
| Catalog 加载 | 147.0 ms | 146.0 ms |
| 进程启动到首屏刷新 | 2,208.8 ms | 1,478.1 ms |

安装中有 91 个启用包和 213 个禁用包。地图浏览仍记录禁用包文件名，实际打开的 Mod 包从 304 个减至 91 个。另行追踪核对了启用包和官图的地图路径及读取文本摘要，以及最终 Campaign、语言和存档。完整 `mods scan` 仍读取禁用包 manifest 并报告其读取问题。

逐轮数据和追踪清单位于本地 `.pist/tests/benchmark_browser_filesystem_ab_20261212.json` 及同名的 baseline/current inventory 文件。这里的耗时是跳过禁用包与内容层整理的合计结果。

[文件系统选型与地图浏览实测](filesystem-backends.md)另列同一批文件访问的后端对照、禁用 ZIP 的分段耗时，以及双方都跳过禁用包后的迁移结果。
