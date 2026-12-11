# 管理接口与 Emby 协议

默认管理地址 `http://127.0.0.1:18080`。JSON 写入请求带 `X-Console-Request: 1`。除会话状态、初始化、登录和健康检查外，管理路由需要有效的 HttpOnly 会话 Cookie。设置保存后以服务器返回值为准。错误响应的 detail 为用户可读文本。

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | /healthz、/api/session | 存活状态、管理员是否初始化及会话状态 |
| POST | /api/setup、/api/login、/api/logout | 首次创建管理员、登录、退出；前两者接收 username 和 password |
| GET | /api/overview、/api/system | 仪表盘、资源与 I/O 指标 |
| GET、PUT | /api/settings | 时区、并发、播放进度、SQLite 和日志设置 |
| GET、POST | /api/servers | 服务器列表、新增 |
| PUT、DELETE | /api/servers/{id} | 完整更新或删除；enabled 控制停用，automatic 控制调度 |
| POST | /api/servers/{id}/copy、/check、/run | 复制、实测连接、任务入队；后两处为同前缀的独立子路径 |
| GET、POST | /api/servers/{id}/watched/{item} | 读取状态；POST 的 action 为 reset 或 unplayed |
| GET | /api/watch-log | 观看状态修改历史 |
| GET | /api/tasks | status、limit、offset 筛选与分页，含内存最新进度 |
| DELETE | /api/tasks/history | 清理已结束周期的终态记录 |
| GET、PUT | /api/bark | 推送设置；密钥只写 |
| POST、GET | /api/bark/test、/api/bark/history | 测试入队、查看投递结果 |
| GET、DELETE | /api/capture | 搜索或清空内存记录；q、path、since、until、limit、offset |
| GET、PUT | /api/capture/config | 来源 CIDR、容量、响应配置 |
| GET | /api/capture/playback-sources | 列出可用于服务器表单的演示播放来源，含 id、name、source、client。创建服务器时将来源 id 传入 profile，可传 client 覆盖快照。 |
| GET、POST | /api/profiles | 列出与新建配置档 |
| PUT、DELETE | /api/profiles/{id} | 编辑、删除 |
| POST | /api/profiles/{id}/copy、/api/profiles/{id}/default、/api/profiles/import | 复制、设默认、导入 |
| GET | /api/profiles/{id}/export、/api/profiles/capture/{recordId} | 导出、从采集记录生成待确认草稿 |

服务器配置字段和校验边界在 `backend/schema.py`，配置档格式在 `backend/profile_model.py`。更新服务器凭据时，空字符串保留相同认证目的地原有值。复制生成独立服务器 ID、独立项目设备标识并关闭自动任务。返回结构不包含密码和 Token。时间字段使用 Unix 秒，媒体的 PositionTicks 使用每秒 10,000,000 ticks。

`target_minutes` 是固定目标或随机范围下限，`target_max_minutes` 是可选上限（分钟）。`cycle.target_seconds` 和任务的 `target` 以秒返回该周期的实际目标。API 的 `bitrate` 仍使用整数 bps，表单换算为十进制 Mbps。`height` 使用像素。两项均接受正整数或 `null`，后者表示不限制。

采集端口 `18096` 的任意测试路径接受 GET、HEAD、POST、PUT、PATCH、DELETE、OPTIONS、TRACE。保留 `/.well-known/keepalive-health` 用于健康检查。管理页面通过 `/api/capture` 查看结果。

## 按需演示会话

管理端 `GET /api/capture/demo` 读取当前演示账号，`POST /api/capture/demo/start` 与 `POST /api/capture/demo/stop` 控制轮次。管理会话受现有 Cookie 和同源写入检查保护。演示令牌仅能访问采集端口的测试内容。

开启期间，采集端提供公共服务器信息、专用用户认证、单影片片库、PlaybackInfo、视频及封面、播放状态上报。支持常见的 `/emby` 前缀和无前缀请求。成功的 AuthenticateByName 返回 User、SessionInfo、AccessToken 和 ServerId。MP4 支持 GET、HEAD 和 Range。普通自定义采集路径沿用配置响应。所有演示字段均在内存中，容器本地只读事件查询通过权限 0600 的 Unix socket 读取同一脱敏环形缓冲。

## 外部接口核对

- 版本、认证、用户和媒体库使用 GET System/Info/Public、POST Users/AuthenticateByName、GET Users/{Id} 及 GET Users/{UserId}/Views。[SystemService](https://dev.emby.media/reference/RestAPI/SystemService.html) · [UserService](https://dev.emby.media/reference/RestAPI/UserService.html) · [UserViewsService](https://dev.emby.media/reference/RestAPI/UserViewsService.html)
- 通过用户 Items 和详情读取媒体，POST Items/{Id}/PlaybackInfo 协商源及 PlaySessionId。直接读取 Videos/{Id}/stream，转码使用服务端返回的流地址。[ItemsService](https://dev.emby.media/reference/RestAPI/ItemsService.html) · [MediaInfoService](https://dev.emby.media/reference/RestAPI/MediaInfoService.html) · [VideoService](https://dev.emby.media/reference/RestAPI/VideoService.html)
- POST Sessions/Playing、Progress、Stopped 上报会话。通过用户 PlayedItems 和 UserData 修改播放状态，并重新读取验证。[PlaystateService](https://dev.emby.media/reference/RestAPI/PlaystateService.html)
- Bark 使用 POST /push，JSON 字段包括 device_key、title、body、group，并检查响应 code。[Bark](https://github.com/Finb/Bark)
- Emby JavaScript API 客户端使用 MediaBrowser 认证方案及 X-Emby-Authorization 头。此项目独立声明名称、设备与版本。[Emby JavaScript 客户端](https://github.com/MediaBrowser/Emby.ApiClient.Javascript/blob/master/apiclient.js)
