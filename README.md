# Venus

当前开发重点是 [Docker Web 版](strm_service/README.md)，源码在 `strm_service/`。它从 115 网盘生成 STRM，联动 MDC-NG 整理和 Emby 入库，并在播放时解析 115 原画直链。

**换电脑继续开发请先看 [开发交接指南](docs/docker-web-development.md)**，包含 Podman 启动、离线测试、数据迁移和待验证事项。另见 [功能对照](strm_service/FEATURES.md) 和 [早期研究记录](docs/115-reuse.md)。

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
