# Venus

Venus 的 [Docker Web 版](strm_service/README.md) 可以在浏览器中管理 115 网盘、提交云下载、整理下载结果，并为视频生成 STRM。接入 MDC-NG 和 Emby 后，可自动刮削、入库，播放时再解析 115 原画直链。Web 版可独立运行。

## Docker Web 功能入口

| 想做什么 | 在哪里操作 |
| --- | --- |
| 让 Emby 播放器直接访问 115 原画 | 在[系统设置 → Emby 302 反代](strm_service/README.md#emby-302-反代)设置 Emby 上游和目录映射。客户端使用独立的 8788 端口。 |
| 检查空目录、排重、导出 SHA1、随机播放视频 | 在「全部文件」打开子目录，再从[百宝箱](strm_service/README.md#百宝箱与系统设置)选择工具。常用工具可以固定到侧栏。 |
| 添加离线任务、选择种子内的文件 | 在[云下载](strm_service/README.md#云下载与离线设置)批量粘贴链接，或导入公开的 BT v1 `.torrent` 文件并勾选。仅有磁力链接时无法选片。 |
| 下载完成后移动或改名 | 打开[离线设置](strm_service/README.md#下载完成后自动整理)，设置归档目录和命名模板。建议先用「仅预览，逐项确认」，在「整理记录」核对结果。 |
| 从其他服务提交任务、查询结果 | 启用 [Webhook](strm_service/README.md#webhook-接入)，用独立令牌访问 `/webhook/offline`。重试时沿用原 `request_id`。 |
| 把网盘视频加入媒体库 | 配置 [STRM 定时增量同步](strm_service/README.md#strm-定时增量同步)和[自动刮削与入库确认](strm_service/README.md#自动刮削和入库确认)。 |

## Docker 快速部署

安装 Git 和 Docker Compose，在终端执行以下命令。

```sh
git clone https://github.com/qvstp001/Venus.git
cd Venus/strm_service
```

首次部署将 `.env.example` 复制为 `.env`。将 `VENUS_ADMIN_KEY` 设为至少 16 位的随机 ASCII 口令。先创建待刮削目录和成品目录，再把两个互不包含的绝对路径分别填入 `INBOX_DIR` 和 `LIBRARY_DIR`。

```sh
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
```

打开 [本机管理页](http://127.0.0.1:8787/)，输入管理口令，在「全部文件」扫码登录 115。创建下载任务前，在「系统设置 → 扫描与同步」勾选「允许手动修改 115 网盘」并保存。自动整理和 Webhook 默认关闭。自动整理只跟踪启用后通过 Venus 网页或 Webhook 新建的任务。

## 更新已有部署

在原仓库的 `strm_service` 目录执行以下命令。保留原来的 Compose 项目名、`.env` 和状态卷。管理口令用于解密设置和扫码会话，升级时请勿重新生成。

```sh
git pull --ff-only
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps
```

如使用附加 Compose 文件，请沿用原来的 `-f` 参数。升级后刷新浏览器。更多说明见[部署与配置](strm_service/README.md)、[功能对照](strm_service/FEATURES.md)、[开发测试与数据迁移](docs/docker-web-development.md)和[早期研究记录](docs/115-reuse.md)。

## Flutter 客户端

仓库根目录的 Flutter 工程面向 Windows 和 Android。两端共用 Flutter 界面，并通过 media_kit 在应用内运行 libmpv。Docker Web 可单独开发和运行。

### 使用

1. 输入 Emby 服务器地址、用户名和密码。局域网可使用 `http://IP:8096`，公网使用服务器提供的 HTTPS 地址。反向代理有路径前缀时请填写完整的 API 根路径，例如 `https://example.com/media/emby`。
2. 在媒体库按片名、电影、剧集或系列合集浏览。打开剧集后可以按季筛选单集，在演员页或媒体详情中选择演员可查看其作品。
3. 在媒体详情中把影片、剧集或合集加入自定义清单。可在「我的清单」中新建、重命名或删除清单，也可移除单个条目。清单按服务器和账号保存在当前设备。
4. 播放时点击「在线字幕」，选择迅雷或 SubtitleCat，然后搜索并选择字幕。SubtitleCat 可加载已有翻译，选择版本后会列出可下载的语言。剧集默认以「剧名 SxxExx」搜索，关键词可编辑。

Venus 当前使用 Emby 原始视频流直连。服务器的登录密码和令牌仅保留在当次使用期间，应用可记住上次的地址和用户名。只有主动搜索字幕时才会向选中的字幕源发送搜索词。

### 开发

使用 Flutter 3.50.2 或与项目依赖兼容的更新版本。Windows 构建需要 Visual Studio 的「使用 C++ 的桌面开发」工作负载和创建插件符号链接的权限。Android 构建需要配置 Android SDK 36 和 JDK，可用 `flutter doctor -v` 检查。

```powershell
flutter pub get
flutter analyze
flutter test
flutter run -d windows
flutter build apk --debug --target-platform android-arm64
```

在 Android 设备连接后，可用 `flutter devices` 查询设备 ID，再运行 `flutter run -d <设备 ID>`。Windows 构建使用 `flutter build windows`。发布 Android 版本前需配置自己的签名，并核对所分发的 libmpv 和 FFmpeg 原生库的许可证与对应源码。 [media_kit](https://github.com/media-kit/media-kit)

### Windows 安装包

使用 `flutter build windows --release` 生成 x64 Release 目录。将 Microsoft Visual C++ x64 可再分发运行库 DLL 放入该目录，再用 PowerShell 7 和 NSIS 3 生成安装程序。

```powershell
./windows/installer/package.ps1 -AppDirectory ./build/windows/x64/runner/Release
```

安装程序输出到 `dist`，默认安装至当前用户的 `%LOCALAPPDATA%\Programs\Venus`，并在开始菜单和 Windows 的已安装应用列表中注册 Venus。
