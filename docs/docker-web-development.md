# Venus Docker Web 开发交接

当前主线是 115 文件管理、云下载与自动整理、STRM、MDC-NG 和 Emby 联动。主要代码都在 [strm_service](../strm_service/)。下文使用 Git 和 Podman 启动独立开发实例。运行种子解析测试还需要 Node.js。使用 Docker Compose 部署或升级请看[仓库首页](../README.md#docker-快速部署)。

## 新电脑第一次运行

以下命令使用 PowerShell。Windows 上先启动 Podman Desktop 的 Linux 虚拟机，运行 `podman info` 确认能连接。首次构建需联网拉取 Python 3.14 基础镜像和依赖。

```powershell
git clone https://github.com/qvstp001/Venus.git
Set-Location Venus
git status -sb
git log -1 --oneline
Set-Location strm_service
podman build -t localhost/venus-dev:local .
```

### 先跑离线测试

在 `strm_service` 目录运行。测试代码只在这里以只读方式挂进容器，正式镜像不包含测试文件。用临时目录、模拟账号和模拟 HTTP 响应，不需要登录 115、MDC-NG 或 Emby。

```powershell
$src = (Get-Location).Path
podman run --rm --network none -v "${src}:/app/strm_service:ro" localhost/venus-dev:local python -B -m unittest strm_service.test_flow strm_service.test_cloud strm_service.test_services strm_service.test_media strm_service.test_offline strm_service.test_proxy
```

在安装 Node.js 的环境中可另运行 `node --test test_torrent.cjs` 检查种子解析。若提示找不到测试模块，检查 Podman 虚拟机能否读取项目目录。也可以在 Python 3.14 虚拟环境安装 `strm_service/requirements.txt` 后，从仓库根目录执行上面的 `python -B -m unittest ...` 部分。

### 启动独立开发实例

以下命令会在本机使用独立卷和 18787 端口，保留现有 8787 实例。首次生成的 `dev.env` 留在本机，请妥善保管其中的管理口令。重复启动已有实例时用 `podman start venus-dev`。

```powershell
if (!(Test-Path -LiteralPath dev.env)) {
    $key = [guid]::NewGuid().ToString("N") + [guid]::NewGuid().ToString("N")
    "VENUS_ADMIN_KEY=$key" | Set-Content -Encoding ascii -Path dev.env
    Remove-Variable key
}
podman run -d --name venus-dev --env-file dev.env -p 127.0.0.1:18787:8787 -p 127.0.0.1:18788:8788 `
  -e VENUS_STATE=/state -e VENUS_INBOX=/media/inbox -e VENUS_LIBRARY=/media/library `
  -v venus-dev-state:/state -v venus-dev-inbox:/media/inbox -v venus-dev-library:/media/library:ro `
  localhost/venus-dev:local
podman logs --tail 20 venus-dev
```

访问 [本机开发页](http://127.0.0.1:18787/)，登录时使用 `dev.env` 中等号后的值。此实例仅启动 Venus。第一次使用可先查看设置和任务页。要接真实 NAS 路径或同时启动三个服务，按[部署说明](../strm_service/README.md#自动刮削和入库确认)配置 Compose。不要让多个实例同时使用同一状态卷或向同一待刮削目录提交任务。

改了源码后重新构建镜像并运行测试。要让开发页使用新镜像，先用 `podman stop venus-dev` 和 `podman rm venus-dev` 移除旧开发容器，再执行上面的 `podman run` 命令。保留命名卷和原口令。

## 从哪里改代码

| 需要处理的功能 | 入口 | 回归测试 |
| --- | --- | --- |
| 独立 Emby 反代、路径映射和设置页 | [server.py](../strm_service/server.py)、[proxy.py](../strm_service/proxy.py)、[proxy.js](../strm_service/proxy.js) | `test_proxy`，开发实例的播放器端口映射为 18788 |
| Web 页面、设置和网盘交互 | [index.html](../strm_service/index.html)、[console.js](../strm_service/console.js)、[console.css](../strm_service/console.css) | 浏览器分别检查桌面、手机宽度和保存后回显 |
| 百宝箱、目录检查和播放 | [tools.js](../strm_service/tools.js)、[cloud.py](../strm_service/cloud.py) | `test_cloud`、浏览器检查目录切换和播放 |
| 云下载、批量提交和种子选片 | [offline.py](../strm_service/offline.py)、[offline.js](../strm_service/offline.js)、[torrent.js](../strm_service/torrent.js) | `test_offline`、`node --test test_torrent.cjs` |
| 下载完成后整理、Webhook 和提交记录 | [automation.py](../strm_service/automation.py)、[automation.js](../strm_service/automation.js)、[web.py](../strm_service/web.py) | `test_offline` |
| FastAPI 路由、管理鉴权、后台调度和播放跳转 | [web.py](../strm_service/web.py) 的 `create_app`、`monitor`、`play` | `test_flow`、`test_media` |
| Linux 扫码、115 文件操作、会话和原文件地址 | [cloud.py](../strm_service/cloud.py) 的 `Cloud`、`Vault` | `test_cloud`、`test_media` |
| 预览、增量生成、SQLite 任务、成品匹配与 Emby 确认 | [pipeline.py](../strm_service/pipeline.py) 的 `Pipeline` | `test_flow`、`test_media` |
| MDC-NG 登录、提交和任务回查 | [media.py](../strm_service/media.py) 的 `Scraper` | `test_media` |
| WebDAV、撤销移动和定时同步 | [dav.py](../strm_service/dav.py)、`cloud.py`、`web.py` | `test_services` |

新增运行时文件时，检查 `.dockerignore` 的允许列表与 `Dockerfile` 的 COPY。更新数据库结构时保留旧任务的播放标识，并验证旧库升级。根目录的 [研究记录](115-reuse.md) 和 `tools/research/` 仅用于复现实验。上游检出目录 `.tooling/references/` 没有提交，不影响 Web 版运行。

## 如果还要迁移已有媒体库

仅换电脑开发时直接克隆即可。如需沿用已生成的 STRM 和历史记录，单独迁移下面的数据。

1. 先关闭增量同步，等待进行中的整理完成，停止会写入这些目录的实例。用 `podman inspect <容器名> --format '{{json .Mounts}}'` 核对实际挂载位置。
2. 安全备份完整的 `/state` 卷（含 `venus.sqlite`）、原管理口令和环境配置。已加密的设置及扫码会话依赖原口令。没有对应的任务数据库，旧 STRM 的随机播放地址无法解析。
3. 保留或迁移待刮削目录、成品目录及 NFO。若同时迁移 MDC-NG 和 Emby，还要分别备份它们的配置卷。密钥、状态库、带播放地址的 STRM 和日志均不要提交到 Git。
4. 新机器恢复挂载并保持原播放域名与端口可达。修改播放根地址只影响新文件。先选一条既有 STRM 验证播放，再核对 Emby 看到的成品路径和媒体库 ID，最后恢复定时任务。

## 下一步验收

- 使用有权下载的公开多文件种子验证选片，确认保存目录中只有所选文件。先用预览模式核对整理计划，再测试移动、改名和同名冲突。用同一个 `request_id` 和请求体重复调用 Webhook，核对 115 只收到一批任务。
- 已在 Podman 中用真实 MDC-NG 和 Emby 4.10.3.0 验证过自动提交、移动及改名、NFO 生成、定时刷新和按路径确认。元数据站点、115 会话与下载数据在隔离环境中模拟。
- 优先使用有权访问的真实 115 大文件验证 HEAD、跳转、拖动续播及过期后重新播放。模拟测试已验证 12 GiB 文件在 6 GiB 处的 `302 → 206`。Linux 端扫码可能让其他同端会话下线。
- 主动提交时关闭 MDC-NG 对同一目录的监控。用一条测试视频确认 `scraping → settling → sent → indexed`。只出现 `sent` 时检查 Emby 成品路径、扫描进度与库 ID。
- 后续开发前在仓库根目录执行 `git pull --ff-only`，提交前检查 `git diff --cached --stat`。使用自己电脑上的 GitHub 登录方式，勿迁移 Git 令牌文件。
