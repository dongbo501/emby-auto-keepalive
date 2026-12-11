# Emby Auto KeepAlive

一个容器运行 Vue 管理后台、FastAPI、Emby 播放调度器、Bark 通知和独立的 HTTP 请求头采集服务。

## 部署

在部署目录下载发布版 Compose 文件，然后启动服务。

```sh
curl -fLO https://raw.githubusercontent.com/dongbo501/emby-auto-keepalive/v1.0.2/docker-compose.yml
docker compose up -d
docker compose ps
```

Compose 从 GitHub Container Registry 拉取 `ghcr.io/dongbo501/emby-auto-keepalive:1.0.2`，支持 Linux AMD64 和 ARM64。部署只需这一份 Compose 文件，应用配置通过网页保存，无需环境变量或 `.env`。

| 服务 | 默认地址 | 用途 |
|---|---|---|
| 管理后台 | http://127.0.0.1:18080 | 首次创建管理员，随后使用账号密码登录 |
| HTTP 采集 | http://127.0.0.1:18096 | 供自有 App 或授权客户端发送测试请求 |

两项服务默认只发布到宿主机回环地址。在远程主机或 NAS 上部署时，可在本机建立 SSH 转发：

```sh
ssh -L 18080:127.0.0.1:18080 -L 18096:127.0.0.1:18096 用户名@服务器地址
```

需要允许局域网设备直连时，在 `docker-compose.yml` 的相应端口映射中将左侧 `127.0.0.1` 改为宿主机的可信局域网 IP，重新运行 `docker compose up -d`。先完成管理员初始化。使用防火墙限制可连接的来源。Docker NAT 下采集器可能看到网桥地址，来源过滤使用实际 TCP 对端。远程管理可由现有 HTTPS 反向代理转发至管理端口。

## 首次配置

1. 浏览管理后台，创建管理员，密码至少 12 个字符。
2. 在「系统设置 → 播放与存储」确认 IANA 时区。默认 `Asia/Taipei`。执行时间和周期日历使用此时区。
3. 添加服务器，填写实际的 Emby API 根地址（例如 `https://media.example.com/emby`）、用户名与密码，或 Token 和对应的用户 ID。
4. 保存后点击「检测」。详情显示版本、用户、可访问媒体库和媒体数量。再次编辑可以勾选探测到的媒体库。
5. 确认服务器已许可自动播放，设置周期、时长、码率和时间。可以手动执行一次，也可以启用自动任务。默认保留原观看状态，可选择在成功后标记未观看并验证进度归零。
6. 在「系统设置 → Bark 通知」保存 Device Key，发送测试通知并查看投递结果。单台服务器可覆盖目的地和通知分组。

服务器的「保号周期」支持固定或随机观看时长。例如目标时长填 45 分钟、随机时长上限填 75 分钟，每个周期会在 45–75 分钟内取一次值。上限留空使用固定时长。任务详情显示本次实际目标，重试沿用已保存的目标和进度。

## 采集与配置档

向采集端口发送一条自有客户端测试请求：

```sh
curl -H 'User-Agent: MyApp/1.0' -H 'X-App-Name: MyApp' -H 'X-App-Version: 1.0' \
  'http://127.0.0.1:18096/check?sample=1'
```

「请求头采集」支持按 UA、客户端、版本、路径和时间筛选。点击「检查」查看记录，再点击另一条记录的「对比」查看变动字段。导出的 JSON 采用相同的脱敏结果。默认保留最近 1000 条，清空或重启会清除内存记录。自定义响应、可信网络及容量在「监听设置」中修改。采集记录包含基本请求信息、脱敏头字段和实际响应字节数。

需要在 App 里登录并播放时，可在「请求头采集 → 演示播放」开启临时演示。用页面给出的独立账号连接同一采集地址，在「演示媒体库」打开「KeepAlive 播放测试」。影片为镜像内的 30 秒 H.264/AAC MP4，支持 HTTP Range 拖动。只有演示登录接口会短暂解析凭据进行校验，请求正文不会进入记录。「结束演示」或容器重启会撤销该轮凭据。

播放器读取到演示视频后，在「Emby 服务器 → 添加服务器 → 客户端请求头配置 → 配置档 → 播放采集」可直接按播放器名称和版本选择来源。选中后会带入采集到的 `Accept` 和 `Accept-Language`，保留项目客户端身份。相同播放器和版本的多次读取合并为一项，重启后也可选择。服务器单独保存选中时的配置及本机修改。

保号容器用 FFmpeg 的 `-re -c copy` 按实时速度读取媒体包，使用时间戳计算进度，无需在部署设备上逐帧解码。要同时避免 Emby 服务端转码，可在「播放设置 → 播放方式」选择 Direct Play。最大码率使用 Mbps（1 Mbps = 1,000,000 bps），最大画面高度使用像素。新建服务器时两项默认不限，可以单独填写。Direct Play 按填写的上限筛选原片，并以原码率、原分辨率直传。升级前已保存的上限会继续生效。

也可在宿主机操作当前单容器的演示会话：

```sh
docker compose exec -T console python -B -m backend.demo_control start
docker compose exec -T console python -B -m backend.demo_control events
docker compose exec -T console python -B -m backend.demo_control stop
```

`events` 仅导出当前演示轮次的脱敏记录。`demo_media` 标识演示视频请求，`bytes_sent` 记录已交给 HTTP 传输层的字节数，`complete` 标识该响应是否全部发出。HEAD 探测的字节数为零。可以结合播放会话上报判断客户端是否已开始播放。

从记录选择「保存为配置档」，填写来源、授权和用途。新增服务器时选择系统默认、本项目、自有 App、授权配置、无额外请求头或已保存的配置档。在表单内调整、预览后单独保存。配置档中的客户端名称和版本用于描述来源；Emby 的认证握手始终声明本项目身份。用户 Token 在独立的账号认证流程中使用。

## 维护

```sh
docker compose logs --tail=100 console
docker compose restart
```

SQLite 在 `/data` 卷，加密密钥在 `/config` 卷。容器重建会重新挂载两卷。备份时同时保存它们。以下命令会短暂停止服务，再从空闲数据库创建备份：

```sh
umask 077
docker compose stop console
docker compose run --rm -T --no-deps --entrypoint tar console -czf - -C / config data > keepalive-backup.tgz
docker compose start console
```

恢复到新部署时先准备好 Compose 文件，将上述备份解包到这两个卷，并保持容器用户 UID 10001 可读写，再启动服务。备份同时包含密文和解密密钥，请按凭据管理。删除卷的命令 `docker compose down -v` 会删除管理员和应用数据。

同一数据卷只允许一个进程实例。默认限制 2 CPU、768 MiB 内存，临时空间为 64 MiB tmpfs。日志写入容器 stdout，轮转为 5 MB × 2。实时播放、SQLite 提交和采集缓冲分别运行，指标在「系统状态」查看。

## 测试

Python 3.12+ 环境执行：

```sh
python -m pip install -r requirements.txt pytest pytest-asyncio
python -m pytest -q
```

镜像构建执行 Vue TypeScript 检查和生产构建。下面的验收命令使用部署镜像、独立测试卷、本地生成的真实 MP4 和回环协议夹具：

```sh
./scripts/acceptance.sh smoke
./scripts/acceptance.sh soak
```

`smoke` 覆盖双监听、单台及并行播放、Emby 会话、观看状态、Bark 和异常退出恢复。`soak` 启动一次独立的 24 小时验收，先执行单台连续 60 分钟，再执行两台并行各 60 分钟，持续采集至满 24 小时。每分钟指标和最终结果写入命令打印的 `artifacts/io-soak-*`。测试容器不发布端口，结束时自动移除。最后一行的 `"passed": true` 表示该次验收完成。

[架构](ARCHITECTURE.md) · [数据库](DATABASE.md) · [API](API.md) · [测试记录](TEST_REPORT.md) · [需求](PROJECT_SPEC.md)
