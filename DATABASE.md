# SQLite 数据库

文件为 `/data/console.sqlite3`。单进程通过 SQLAlchemy 2.x StaticPool 复用 SQLite 连接，写操作在同步短事务内完成，外部网络等待始终在事务之外。SQLite 开启 WAL、外键及内存临时表，synchronous=NORMAL，默认 busy_timeout 5000 ms、缓存 8192 KiB、WAL 检查点 512 页。

| 表 | 主要内容与约束 |
|---|---|
| admin | 单行管理员名及带随机盐的 scrypt 派生值 |
| settings | 全局时区、调度、播放器、历史保留及 SQLite 配置 |
| servers | 独立配置 JSON、加密凭据、设备标识、检测结果、周期起点和上次完成时间 |
| tasks | 服务器外键、周期起点、任务状态、有效秒数、唤醒时间、尝试次数、媒体及会话日志 |
| watch_log | 手动重置进度或标记未观看的审计记录；任务内的状态处理保存在 tasks.media 与 watch_result |
| bark_config | 加密的全局 Bark 配置 |
| deliveries | 异步发件箱、状态和重试时间；任务与通知类型唯一，单台服务器覆盖的目的地使用加密快照 |
| capture_settings | 采集开关、CIDR、响应 JSON / 状态及容量 |
| playback_sources | 最近新增的 128 个演示播放器及版本，仅保存来源名称与可复用的内容协商头，重复读取相同配置不写库 |
| profiles | 配置档、来源与授权、创建 / 更新时间；部分唯一索引保证最多一个默认档 |

`tasks` 另设部分唯一索引，仅允许每台服务器有一个 queued、running 或 retry 任务。删除服务器会级联删除其任务和状态修改记录。已终结历史按保留期限清理，当前周期的结果用于防止重复调度。

`backend/migrations.py` 按版本顺序执行 SQL，变更与 `PRAGMA user_version` 一起提交。数据库版本高于软件时拒绝启动。原始采集内容只存在有界 deque 中，默认容量 1000，每项限制头数量及字段长度。媒体缓存只保留一次尝试使用的有限候选，配置缓存上限 128 项，管理会话上限 64 项。
