# 运行时性能日志

Pist CLI 启动工作流时自动启用性能日志，源码工作区默认写入 `.pist/logs/pist-<PID>-<启动标记>.log`。安装版使用 Pist 用户数据目录，`PIST_DATA_DIR` 覆盖目录时日志也随之移动。日志为 UTF-8 JSON Lines，不输出到 Textual 界面。每个进程单独轮转，单文件上限 5 MiB，保留 `.1` 至 `.3` 三个备份。启动时保留最近八份进程日志和仍在使用的日志。开始记录前的操作无法追溯，更新后需要重启正在运行的 Pist。

## 查看最近的新增与同步

在仓库根目录执行 PowerShell：

```powershell
Get-ChildItem .pist/logs/pist-*.log | Sort-Object LastWriteTime -Descending |
    Select-Object -First 1 | Get-Content -Tail 1000 |
    ForEach-Object { $_ | ConvertFrom-Json } |
    Where-Object operation -eq 'records.sync' |
    Select-Object -Last 10 -Property timestamp, local_id, kind, elapsed_ms, requests, outcome
```

`kind=add` 表示新增，`update` 表示已关联记录的核对或更新；若核对前失败，kind 可能尚未确定。`elapsed_ms` 是当前操作的墙钟耗时，不是 CPU 用时。`requests` 是该操作及子阶段尝试发出的 HTTP 调用次数，包括失败请求，不表示服务端一定收到了请求。字段读取、表格定位、记录分页、写入以及新增选项后的字段刷新均计入。

后台入口 `records.background_sync` 另外记录 `queue_wait_ms` 和 `pending`，其 elapsed_ms 从任务开始执行计起，不含排队等待；它可能包含等待前台交互结束的时间。`records.sync` 覆盖真正的核对和提交。批量同步还记录 `RecordSyncBatch.finish`。成功完成的新增通常为一次 getFields 与一次 addRecords，首次表格定位或未知选项会增加请求；未确认新增恢复仍可能全表读取。

编辑器在保存本地并入队后即可返回。单条写入已经获得并保留远端 ID、但仍需刷新选项时，界面先提示“远端已写入，后台确认中”；刷新和字段校验通过后才提示同步完成，失败则提示确认未完成并保留关联。中间提示不是同步成功，也不推进确认时间；日志中的 records.sync／records.background_sync 耗时仍包含完整确认过程，不能将其结束时间误认为提前提示的时刻。整个过程沿用同一后台队列，不在 CLI 启动或打开编辑时预取定位，也不额外拆出脱离队列的任务。

## 阶段关联与结果

每条事件包含 UTC `timestamp`、进程 PID、`operation`、`elapsed_ms`、`outcome`、`trace_id`、`span_id` 和 `parent_id`。同一调用链使用相同 trace_id，parent_id 指向直接父阶段；异步任务与 `asyncio.to_thread` 保留上下文。并发任务不会共用当前阶段；后台任务可延续创建它的上下文，即使前台阶段已经返回。

普通阶段的 outcome=ok 表示正常返回，不意味着其返回的业务判断为真；`records.sync` 和后台同步额外将未同步结果标为 failed。抛出异常为 error，协程取消为 cancelled，异常类型写入 error_type；这些事件不改变异常或取消的传播。HTTP 子阶段还记录 API 操作名、分页 offset／limit、返回行数、HTTP 状态和 API 返回码；失败越早，可记录的字段越少。

先找到慢的总操作，再按 trace_id 和 parent_id 查找子阶段。嵌套耗时包含关系，不能直接求和；并行字段与记录请求的耗时也不能相加当作总耗时。日志用于确定慢在哪一段，进一步分析 CPU 热点仍使用低开销 profiler。

## 当前覆盖

| 路径 | 主要阶段与上下文 |
| --- | --- |
| 启动与扫描 | 命令生命周期、Mod 扫描、Catalog 组装与整合。 |
| 存档 | 槽位加载、统计投影、跨存档聚合及按需会话 XML 解析；槽位号、地图统计条数和会话 XML 字符数。 |
| 地图 | 记录准备、预览及地图跳转时的二进制解码；解码字节数、实体统计、详情刷新和记录字段准备。 |
| 目录缓存 | Collab 图标缓存读写、日志引用读取，引用缓存命中状态。 |
| 记录 | SQLite 保存、列表读取、远端快照落地、同步确认、列表重建／筛选、改号规划、后台排队与执行。 |
| 网络 | 凭据加载耗时、腾讯表格定位与每次 API 调用、GameBanana 查询及缓存命中。 |
| 预览与路线 | 地图跳转请求、状态数据生成及路线保存。 |
| 实体审计 | 报告导入、实例收集、摘要查询和规则候选推导。 |

关键边界始终记录；地图解码、实体统计、会话解析和规则推导正常返回时只记录达到 50 ms 的调用，失败则始终记录。细粒度事件按操作记录，批处理总耗时由外层记录。浏览器 JavaScript 绘制与 GPU 耗时不在 Python 日志覆盖范围内。

## 边界与启用方式

计时设施位于 `pist.timing`，由 Pist CLI 配置日志路径和轮转。直接调用 Pist 的 Python 接口时，可显式调用 `pist.logging_setup.configure_logging()`。Pist 通过 Berries 的可选接口观察地图解码和 GameBanana 查询。查询 Collab 保留会话时，Pist 仅在 `entry.has_value` 为 `False` 时对读取 `entry.value` 计时，已有解析结果或直接赋值时跳过计时。

日志不检查或输出任意函数参数、返回值、异常文本、HTTP 请求体、响应体、凭据、表格单元格或用户评价；调用点只显式添加编号、计数、缓存状态等必要标识。文件创建失败时启动会给出警告，业务仍可运行。日志不增加网络请求、回读、自动重试或持久化事务，也不改变新增保护、异常与取消语义。
