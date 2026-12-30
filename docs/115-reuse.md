# Venus 的 115 Web 版复用评估

> 本文保留早期技术选型和离线实验。当前实现以 [Docker Web 开发交接](docker-web-development.md) 和 [部署说明](../strm_service/README.md) 为准。Web 版采用 FastAPI 和原生 JavaScript，默认使用 Linux 端扫码，另支持已有开放平台令牌。大文件取址使用 p115cipher。下文的 Vue 和 SDK 方案仅作历史参考。

先用 Vue 3 / TypeScript 做 Web 界面，保留现有 Flutter 客户端。第一版只串起选账号、浏览目录、搜索、选集和播放。把 115 请求放在服务端，Web 和 Flutter 共用一套接口。片名识别和字幕解析可先在浏览器中运行，避免为几个纯函数增加常驻 Node 服务。

## 本地快照

四个独立浅克隆在 `.tooling/references/`，由 Venus 原有的 `.gitignore` 忽略。链接固定到实测提交。没有把上游源码并入产品或运行整套上游应用。

| 项目与提交 | 在 Web 版中承担的功能 | 授权文件 |
|---|---|---|
| [115master · c588fb0](https://github.com/amasun/115master/tree/c588fb00718da48b75f1e9eed46dca7f4a6aea84) | 片名、季集、字幕转换 | 根 LICENSE 为 MIT，署名 cbingb666 |
| [115-yingshiku · d343c86](https://github.com/xiaohuihuiGit/115-yingshiku/tree/d343c86c8379453e59d0e8c99d9a9fd97dda24d7) | 分类、画质和 HLS 列表 | 根 LICENSE 为 MIT，按 NOTICE 一并保留两份文件，署名小灰灰 |
| [115-plus-desktop · 8b2252b](https://github.com/lvzhenbo/115-plus-desktop/tree/8b2252bb8cf97d81d8022fe6a3f391c962568213) | 字幕解析和 API 字段参考 | 根 LICENSE 为 MIT，署名 lvzhenbo |
| [p115client · 7d98bd4](https://github.com/ChenyangGao/p115client/tree/7d98bd46494b98c9d1b3e84c43482eba11e0067f) | 服务端 SDK 候选 | 根 LICENSE 和 pyproject 声明 MIT，另见下文的文件冲突 |

如果移入 Venus，建议按来源分目录保留版权、许可证原文、提交号和本地改动说明。下表的“直接用”指运行逻辑通过样例，无须移植整套应用。模块解析、类型声明和打包仍需接入目标工程。

## 已用原始模块验证

| 上游路径与入口 | 使用方式 | 已验证的边界 |
|---|---|---|
| `115master/apps/monkey/src/utils/mediaIndex/cinemaTitleParser.ts` 的 `parseCinemaTitle` | 连同同目录 `protectedFolders.ts` 取用 | 可分离片名与年份。`03.mkv` 要传父目录作为第二个参数才能补片名 |
| `115master/apps/monkey/src/pages/library/components/detail/episodeGrouping.ts` 的 `sortAndGroupEpisodeFiles` | 复用排序逻辑，修改 `@/` 导入和 `LibraryFileItem` 类型引用，输入按同一剧集预分组 | 跨季按数字排序，E02 在 E10 前。保留原始字符串 ID |
| `115-yingshiku/lib/classify.js` 和 `quality.js` | 两个独立 CommonJS 模块，前端打包时转为 ESM 或配置 CommonJS 转换 | `parse`、`best` 可用作候选标签和排序。画质来自文件名和大小，不能证明真实码率 |
| `115master/packages/utils/src/subtitle/index.ts` 的 `srtToVtt` | 单文件直接转 WebVTT，适合浏览器原生字幕轨 | 测过 BOM、CRLF、双语字幕和毫秒时间码 |
| `115-plus-desktop/src/utils/subtitles/{detect,textParser,types}.ts` | 自绘字幕时用 `parseTextSubtitle`。把 `SubtitleItem` 类型指向本地定义或带上 `src/api/types/video.ts` | SRT 和 VTT 都能解析为时间和纯文本，样式标签被移除。ASS/SSA 需要独立渲染器 |
| `115-yingshiku/lib/hls-direct.js` 的 `directList` | 只用于受信任的 HLS 主列表，保持来源校验和播放鉴权在服务端 | 双档样例可去掉 4K、补全相对地址和删除悬空音轨组。未验证实际 CDN、跨域、拖动和音轨切换 |

**不要用生成名称做唯一键。** 实测 `晨光.S01E01.1080p.mkv` 和 `晨光.S01E02.1080p.mkv` 在 `classify.buildName` 下同名。保留原文件名，数据库用账号和文件 ID 标识文件，季集号只参与展示。自动整理先做预览和重名检查。

## 服务端接口和数据模型

建议在 FastAPI 中为每个账号注入独立的网盘适配器。把 `p115client` 当作可替换依赖，通过小范围接口接入。用 Python 3.14.5 和 PyPI 版本 `0.0.9.8.6` 做了验证，核对过该版本的 `client.py`、`tool/attr.py` 与本地快照内容一致（忽略换行差异）。

| 功能 | 源码位置（相对 p115client 仓库） | 验证结果或接入要点 |
|---|---|---|
| 扫码 | `p115client/client.py` 的 `login_qrcode_token_open`、`login_qrcode_scan_status`、`login_qrcode_access_token_open` | 仅读源码。需自己的开放平台应用和用户授权。由服务端维护扫码会话、过期、取消与刷新，浏览器只持 Venus 会话 |
| 目录 | `P115OpenClient.fs_files`，第 3363 行 | 模拟验证异步请求会保留 cid、offset、limit。后台扫描显式传 `record_open_time=0`，该版本默认 1 |
| 文件字段 | `p115client/tool/attr.py:614` 的 `normalize_attr` | 两套模拟字段 `fid/fn` 和 `file_id/file_name` 都能转换。传 `simple=True, parse_int=False`，输出时仍显式把 ID 转字符串、大小转整数。文件夹可以没有 pickcode |
| 搜索 | `P115OpenClient.fs_search`，第 3723 行 | 验证目录范围和搜索词。适配器应显式限制分页大小，拒绝无意的空查询 |
| 播放 | `P115OpenClient.fs_video`，第 3959 行 | 模拟验证 local=0 和 local=1 的请求及 User-Agent 透传。HLS 与原画的实际可用性需实测 |
| 字幕、离线任务 | `fs_video_subtitle`、`clouddownload_task_list`、`clouddownload_task_add_urls` | 仅读源码。先核对账号能力，再实现写操作，避免重试重复提交 |

浏览器与 Flutter 端统一接收 `{accountId, id, parentId, name, isDir, size}`，三个 ID 都用字符串。保留服务端内部的 pickcode 映射。用 `(accountId, id)` 索引网盘对象，用户进度额外按 Venus 用户隔离。播放时再申请短期地址，避免把 URL 当成媒体主键。对需要特定请求头的流，在服务端校验文件访问权限和上游地址后转发，保留 Range、Content-Range 和 206 响应。

### 不宜直接移植的部分

- **桌面 UI 和网络层**。115-plus-desktop 的 `src/views/Home/HomeView.vue:45` 起使用 Tauri 窗口、事件和对话框。`src/utils/http/alova.ts` 引用了 Tauri HTTP 适配器，`src/views/VideoPlayer/customLoader.ts` 与字幕 `loader.ts` 也使用原生插件。保留 API 字段和交互参考，Web 端改用自己的请求层。
- **油猴应用与重复文件清理**。115master 的 `packages/drive115/src/core/deps.ts` 要求两套请求对象，并依赖工作区内的 shared 包。`apps/monkey/src/utils/mediaIndex/deduplicator.ts` 又依赖标记、分段与评分规则。首版先列出疑似重复项，不自动删除。
- **多账号、刮削与进度存储**。115-yingshiku 的 `lib/n115.js:12,57,92` 使用一个 Cookie 文件及模块级缓存。`lib/meta.js` 和 `lib/progress.js` 采用本地 JSON。可以参考字段与查找流程，账号凭据、元数据和进度改由独立服务管理，进度存 SQLite。
- **只读扫描**。SDK 的 `p115client/client.py:2488` 中，取 `pickcode_stable_point` 遇到本地缓存缺失时会尝试创建“云下载”目录。只读流程直接使用列表返回的 pickcode，避免触发该属性。
- **现有 Venus**。`lib/emby.dart` 的 `MediaItem` 可以参考，`lib/player.dart:42` 直接调用 Emby。后续将播放入口抽成按来源获取播放地址和请求头的接口，让 Emby 和 Venus Web API 各自实现，沿用 Flutter 和 media_kit。

### 依赖与分发前核对

更正之前“四个项目都是 MIT”的简化判断。四个根 LICENSE 都是 MIT，但 `p115client/LICENSE_zh` 写的是 GPLv3。其 `client.py:53–58` 直接导入的三个包，`p115cipher 0.0.6`、`p115oss 0.1.2`、`p115pickcode 0.0.5.4`，在仓库 `modules/` 对应目录及此次安装的 wheel 中均出现 MIT 元数据与 GPLv3 许可证正文不一致的情况。该记录只描述核对结果。发布镜像、安装包或复制代码前需澄清适用授权，或按官方文档独立实现所需的少量 OpenAPI 调用。当前两个脚本只引用外部模块，没有把上游源码复制到 Venus。

## 离线验证与复现

在 Venus 根目录运行。Node.js 22.23.2 直接加载三个检出目录的 JS/TS 文件，解析钩子只补齐三个路径。Python 脚本隔离导入缓存，用模拟请求替代网络传输。7 项 Node 和 5 项 Python 检查通过。没有登录账号、执行网盘操作、测试真实流媒体、构建 Web 应用或 Docker 镜像。

```powershell
node --test --test-reporter=spec tools/research/check-115.mjs
.tooling/reuse-py314/Scripts/python.exe -B tools/research/check_p115.py
```

请先使用 `node --version` 核对 Node 22 版本。新环境运行研究脚本前，按表中提交将仓库检出到 `.tooling/references/<仓库名>`。Python 环境可用以下命令建立，列出本次关键版本，并未锁定全部间接依赖。

```powershell
uv venv --python 3.14 .tooling/reuse-py314
uv pip install --python .tooling/reuse-py314/Scripts/python.exe --only-binary :all: "p115client==0.0.9.8.6" "python-concurrenttools==0.2.1.1" "python-download==0.0.4.1"
```

- Python 3.12.13 下 SDK 的 `tool/iter_nodes.py:22` 导入 `os.process_cpu_count` 失败，即使降低并发库版本也未解决。
- Python 3.14.5 下默认解析到 `python-concurrenttools 0.2.3`，缺少 SDK 所需的 `run_as_thread`。上述版本组合可以导入并通过测试，仍会看到上游 download.py 和 iterdir 的 SyntaxWarning。
- 真机验收优先检查授权、不同账号目录隔离、过期后重新取流、拖动续播和浏览器解码支持。确认这些能力后再接入影视库批量索引。
