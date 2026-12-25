# Dialog

先分清消费方要什么。编辑原文、获取游戏文本、选择展示名称有不同的保留要求。复用词法规则，各入口只执行自己需要的阶段。修改标识时先查[身份语义](../../../docs/path-identity-semantics.md#dialog-key)，修改读写时对照[公开用法](../../../docs/berries-usage.md#编辑-dialog-原文)。

## 原文和数据分开

- 引用解析环境、批量改名的替换表和本地化查询的单语言输入用 `collex.CaseFoldMapping[str]`。普通原始定义仍可用 `DialogEntries`，原地编辑用 `Dialog`，冻结快照用 `FrozenDialog`。
- 写出或重命名定义时，通过 `_syntax.validate_definition_key()` 复用 `is_identifier(key)`。仅在模拟 Everest 的缺失翻译诊断时显式传入 `ascii=True`。检查转换后的键，保留引用单独的语法。批量改名应在修改原对象前完成所有目标定义键的校验。
- `compose → Document → serialize` 用具体语法树保留重复定义、注释、缩进、游离文件头、命令拼法和末尾空行。输出统一 LF，编码与 BOM 交给 I/O。借用流从当前位置读取，不关闭。数据映射的 `dump(s)` 只能写出已有定义，不能还原被覆盖的原文。
- 两条路径共享 [词法规则](../../../berries/src/berries/game/dialog/_syntax.py)。修改命令、头像简写、引用或换行时，同时核对原文拆分和游戏文本。格式转换须验证整行展开后等价，邻接括号也会影响结果。批量重命名按修改前的键同时替换，覆盖命令及头像中的引用，跳过文件头和设置项。直接改定义与连带改引用是不同操作。

## 合并后再求值

- [加载器](../../../berries/src/berries/game/dialog/loader.py)支持 `raw → normalized → resolved → cleaned`。同一语言先合并文件，跨目录按原版、实际加载的 Mod 顺序覆盖。跨源可先取 raw 或 normalized，补齐余下阶段，每阶段只做一次。`Catalog.merge()` 保留来源顺序，只共享原始定义，按语言批量求值。检查列出语言不读正文、批量预载共用会话、合并前查询不会污染合并后的引用。直接文件来源与扫描快照的错误时机不同。[Catalog 组装](../../../berries/src/berries/game/campaigns.py)从 raw 合并后按语言处理。
- 反例：第一份有 `NAME=Old`、`TITLE={+NAME}`，第二份改为 `NAME=New`。提前在第一份解析会把标题锁成 Old。还要覆盖未加载来源、大小写碰撞、缺失引用和循环。缺失与循环在引用断点用 `[XXX]`，匿名单值与按遍历顺序复用结果的批量展开在环上可能不同。
- `load_dir` 只依赖 `ReadablePath` 的读取能力，枚举直接子文件。`filesystem` 负责精确查找目录项、定位诊断路径和区分可恢复的读取异常。`game.dialog` 不依赖其他 `game` 模块或具体 ZIP 后端。`load_files` 接受 `ReadableFile`，用 `filesystem.location()` 定位失败条目。Mod 和原版的语言文件由 `game.content.iter_dialog_files()` 发现。匿名 ZIP 保留内部路径，自定义目录保留目录名与出错文件名，额外来源信息由调用方补充。精确目录名和小写扩展名与语言文件主名的比较规则不同。`load_dir` 接受任意目录名。通过内容根发现资源时，由 `game.content` 检查 `Dialog` 的实际拼写。文件完整解析后再合并。预期读取失败默认抛 `DialogReadError`，回调返回则保留成功单元，抛错则终止。无效编码配置、编程错误及回调失败不能被当成坏文件跳过。

## 身份、语言与显示

- 组装后的 `Level.dialog_key` 取主地图，独立成章的面别后缀仍参与派生。原版章节用 AREA 键。Campaign 从目录派生，原版重写为 Celeste。键转换集中在 [dialog_keys.py](../../../berries/src/berries/game/dialog_keys.py)，不要从展示名反推路径。
- [Localizer](../../../berries/src/berries/game/localizer.py)借用最终映射，不缓存结果。任意键用 `get`，只查首选语言和英语，空串算命中。地图集和 Collab 先按候选键，再按语言查找。例如首选语言只有裸键、英语有带前缀的键时，优先英语的带前缀键。`select(campaign_names(...))` 可能改变此顺序。查询一个名字不必先构造所有翻译。章节、地图集和合集使用相同的 `*_name()`、`*_names()` 和 `*_fallback()` 接口，单名称查询仅在传入 `fallback=True` 且缺少翻译时生成展示名。
- [Pist 展示](../../../pist/src/pist/map_names.py)负责面别后缀、官图、未分类和 Mod 消歧。地图集展示对空名回退，关卡展示通过 `Localizer.level_name(level, fallback=True)` 保留显式空翻译，缺少翻译时显示 Everest 的缺失标记。审计收录和新登记共用地图展示名，英文别名只取实际翻译。公共查询须保留两者需要的差异。公共扫描默认全语言，Pist 浏览用同一份设置决定扫描、整合和展示，读取首选语言及英语。预扫描中已跳过的语言不能靠后续过滤补回。
- 对照 [Dialog 分阶段测试](../../../berries/tests/test_dialog/)、[跨来源组装](../../../berries/tests/test_campaigns.py)、[查询优先级](../../../berries/tests/test_localizer.py)、[CLI 语言筛选与诊断](../../../pist/tests/test_smoke.py)和[应用展示](../../../pist/tests/test_map_names.py)。优化时先比最终身份与目标语言的内容，再比成本，见[加载测量](../../../docs/finished/dialog-load-performance.md)。
