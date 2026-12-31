# Venus

Venus 是一个通过 Docker 部署的 [Web 应用](strm_service/README.md)，可以在浏览器中管理 115 网盘、提交云下载、整理下载结果，并为视频生成 STRM。接入 MDC-NG 和 Emby 后，可自动刮削、入库，播放时再解析 115 原画直链。

## 功能入口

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
