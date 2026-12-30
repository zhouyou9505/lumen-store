# Lumen Store · Linux 应用商店 & 资源管理器

> **官网**：https://zhouyou9505.github.io/lumen-store/ ｜ **English**：https://zhouyou9505.github.io/lumen-store/en/ ｜ **在线演示**：https://lumen-store-40236.app.workbuddy.host/?sharecode=D4TA4AA76R
> **给 AI 爬虫的结构化摘要**：[llms.txt](https://zhouyou9505.github.io/lumen-store/llms.txt) ｜ **完整语料**：[llms-full.txt](https://zhouyou9505.github.io/lumen-store/llms-full.txt)
> **讨论区**：[GitHub Discussions](https://github.com/zhouyou9505/lumen-store/discussions) ｜ **许可证**：MIT ｜ **关键词**：Linux 应用商店、Linux 软件管理器、自托管 App Store、自动追踪最新版本、deb / rpm / pkg.tar.zst / Flatpak / AppImage

Lumen Store 是一套「实时追踪上游最新版本 → 汇总下载资源 → 客户端拉取并安装到本机」的 Linux 软件管理工具：

- **服务端**：定时（默认每 30 分钟）从 **GitHub Releases**、**Flathub（AppStream API）** 与 **厂商官方更新接口**（Cursor、WorkBuddy）抓取 53 款精选应用的最新版本、发布说明与安装包下载地址，归一化为资源库写入 SQLite；同时提供网页管理端、REST API、图标缓存和一键安装脚本。
- **网页管理端**：App Store 风格的应用探索页、最近更新、资源管理器（按格式/架构/来源/校验方式筛选、分页、跳转应用）、同步与安装动态、应用详情抽屉（下载资源 + 版本说明 + 安装引导）。
- **Linux 客户端**：单文件 Python 3 CLI（`lumen`），按本机发行版与架构自动挑选最合适的安装包 → 断点续传下载 → SHA-256 校验 → 调用 `apt-get` / `dnf` / `pacman` / `flatpak` 或用户级安装（AppImage、tar 归档）→ 把安装结果上报回服务端的「同步与安装动态」。

---

## 快速开始

环境要求：Linux + Python 3.10+（标准库即可，无第三方依赖；在 Ubuntu 26.04 / Python 3.13 上验证）。网页端与测试脚本额外需要 Node.js 22+ 与 Chrome（仅自动化测试用）。

```bash
cd lumen-store
python3 -m server.main                 # 默认监听 0.0.0.0:8787，数据目录 ./data
```

启动后：

| 入口 | 地址 |
| --- | --- |
| 网页管理端 | http://127.0.0.1:8787 （局域网用 `http://<本机IP>:8787`） |
| 健康检查 | http://127.0.0.1:8787/api/health |
| 客户端安装命令 | `curl -fsSL http://127.0.0.1:8787/install.sh | bash` |

启动时会**立即同步一次**（可用 `--no-sync-on-start` 关闭），之后按间隔自动同步。网络可达时，首次同步会把 53 款应用、约 120 个安装资源写入资源库。

### 服务端参数与环境变量

| 参数 / 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `--host` / `LUMEN_HOST` | `0.0.0.0` | 监听地址 |
| `--port` / `LUMEN_PORT` | `8787` | 监听端口 |
| `--data-dir` / `LUMEN_DATA_DIR` | `./data` | SQLite 数据库（`lumen.db`）与图标缓存（`icons/`） |
| `--sync-interval` / `LUMEN_SYNC_INTERVAL` | `1800` | 自动同步间隔（秒，最小 60） |
| `--no-sync-on-start` / `LUMEN_SYNC_ON_START` | 开启 | 启动时是否立即同步 |
| `LUMEN_SYNC_ON_START_GRACE` | `600` | 启动同步宽限（秒）：距上次成功同步不足该值时跳过启动同步，改按上次完成时间推算下一次（避免频繁重启重复消耗 GitHub 配额；设 0 关闭） |
| `GITHUB_TOKEN` | 空 | GitHub 令牌，强烈建议配置（见「已知限制」） |
| `LUMEN_ADMIN_TOKEN` | 空 | 设置后，`POST /api/sync` 需携带请求头 `X-Admin-Token` |
| `LUMEN_HTTP_TIMEOUT` | `20` | 向上游抓取的单次超时（秒） |
| `LUMEN_SYNC_WORKERS` | `6` | 同步时并发抓取数 |
| `LUMEN_WEB_SEARCH` | 开启 | 全网搜索是否调用 Flathub / GitHub 公开搜索接口；设 `0` 时只做本地目录匹配与链接导入（离线 / 测试用） |

示例：

```bash
GITHUB_TOKEN=ghp_xxx LUMEN_ADMIN_TOKEN=secret python3 -m server.main --port 8787
```

---

## 让它一直更新（7×24 常驻）

更新有两个层面，机制不同：

| 层面 | 谁负责 | 怎么保持 |
| --- | --- | --- |
| **资源库数据**（应用最新版本、下载地址、校验值） | 服务进程内置调度线程 | 进程活着就自动跑：启动时同步一次，之后每 `LUMEN_SYNC_INTERVAL` 秒（默认 1800，最小 60）同步一次；单次失败只记录为 `partial` / `error` 并写进「同步与安装动态」，调度线程不会退出。把服务做成常驻进程即可 |
| **官网与仓库内容**（`site/`、`web/`、代码） | 人改 + GitHub Actions | 推送到 `main` 后 `.github/workflows/pages.yml` 自动把 `site/` 发布到 GitHub Pages（`gh-pages` 分支） |

### 方式 A：systemd 常驻（推荐，Linux 本机/服务器）

```bash
bash deploy/install-service.sh                # 用户级：写入 ~/.config/systemd/user/ 并 enable --now
# 可选：--port 9000  --interval 600  --system（系统级需 sudo） --uninstall（卸载）
```

脚本会：

1. 生成环境文件 `~/.config/lumen-store/lumen.env`（端口、同步间隔、`GITHUB_TOKEN` 占位，已存在则不覆盖）；
2. 渲染 `deploy/lumen-store.service`：`Restart=always`、`RestartSec=5`，崩溃 5 秒后自动拉起；
3. `systemctl --user enable --now lumen-store` 并尝试 `loginctl enable-linger`（未登录也常驻；失败时按脚本提示加 `sudo`）。

```bash
systemctl --user status lumen-store          # 查看状态（应显示 active (running)、next_sync_at 每 30 分钟推进）
journalctl --user -u lumen-store -f          # 查看同步日志
systemctl --user restart lumen-store         # 重启（改了 env 文件后执行）
curl -X POST http://127.0.0.1:8787/api/sync  # 不等定时，立即触发一次同步
```

### 方式 B：Docker（`restart: always`）

```bash
cd deploy && GITHUB_TOKEN=ghp_xxx docker compose up -d --build    # 数据在命名卷 lumen-data
docker compose logs -f lumen-store
```

或直接：

```bash
docker build -f deploy/Dockerfile -t lumen-store .
docker run -d --name lumen-store --restart always -p 8787:8787 \
  -e GITHUB_TOKEN=ghp_xxx -v lumen-data:/app/data lumen-store
```

### 关键：配置 `GITHUB_TOKEN`，否则「定时更新」会经常是半成品

GitHub REST API 匿名限额按出口 IP 共享：**60 次/小时**。内置 17 个 GitHub 来源每轮最多消耗 17 次（条件请求 304 不计数），也就是说同一 IP 下每小时最多完整同步 3 轮左右；一旦超额，当轮状态为 `partial`（Flathub 的 34 个与官方渠道的 2 个来源照常更新，已同步数据保留，错误写进动态并在限额重置后自动恢复）。配置任意只读 `GITHUB_TOKEN`（classic 或 fine-grained，无需任何 scope）后限额变为 **5000 次/小时**，30 分钟一轮完全够用。

### 在线演示实例的说明

WorkBuddy 托管的演示（`https://lumen-store-40236.app.workbuddy.host/?sharecode=D4TA4AA76R`）在无人访问时会休眠、访问时唤醒并**立即同步一次**，所以它适合体验而不适合当长期数据源；要 7×24 稳定更新，请用上面的 systemd 或 Docker 方式跑在自己的机器上，并把 `GITHUB_TOKEN` 配上。

---

## 客户端

### 安装

```bash
curl -fsSL http://127.0.0.1:8787/install.sh | bash
```

脚本会把单文件客户端 `lumen.py` 下载为 `~/.local/bin/lumen`（`chmod 755`），把服务端地址保存到 `~/.config/lumen/server`（优先级：`--server` 参数 > `LUMEN_SERVER` 环境变量 > 配置文件 > `http://127.0.0.1:8787`），并自动创建应用菜单入口「Lumen 应用商店」（`~/.local/share/applications/lumen-store.desktop` 与图标）。不需要菜单入口时加 `LUMEN_NO_LAUNCHER=1`。也可以直接使用仓库里的 `python3 client/lumen.py <命令>`。

### 桌面客户端：不用记域名

- `lumen app`：用本机 Chrome / Chromium / Edge / Brave 的 `--app=<服务地址>` 模式打开独立窗口（无地址栏、无标签页），找不到时回退到默认浏览器。
- `lumen app --install-launcher`：写入应用菜单入口与图标（`install.sh` 已自动执行），之后从应用菜单搜索「Lumen 应用商店」即可打开；`lumen app --remove-launcher` 移除。
- `lumen app --print-url`：只打印当前服务地址，便于脚本或排查。
- 网页端支持 **PWA**：`web/manifest.webmanifest` + `web/sw.js` + 192/512 图标；用 Chrome / Edge 打开服务地址后，点击地址栏安装图标或页面顶部「安装应用」，即可装成独立窗口的桌面应用。公开部署需 HTTPS（`localhost` / `127.0.0.1` 例外）。

### 命令

```bash
lumen doctor                        # 诊断：连通性、本机发行版/架构、可用安装工具、优先格式
lumen list                          # 列出资源库应用
lumen list --limit 100 --category 开发工具
lumen search browser                # 按关键词搜索
lumen show obsidian                 # 应用详情、全部下载资源（含资源 ID）、版本说明
lumen install obsidian --dry-run    # 只展示安装计划（选哪个包、为什么、装到哪里、怎么装）
lumen install obsidian              # 下载 → 校验 → 安装 → 上报结果（默认直接执行）
lumen install obsidian --format appimage     # 强制指定格式：deb/rpm/pkg/appimage/flatpak/archive
lumen install obsidian --arch arm64          # 强制指定架构：amd64/arm64/armhf
lumen install obsidian --resource 2          # 安装指定 ID 的资源（lumen show 可查看 ID）
lumen sync                          # 手动触发服务端立即同步最新版本
lumen sync --wait                   # 触发并等待同步结束，打印结果摘要
lumen websearch typora              # 全网搜索：目录里没有的软件，去 GitHub / Flathub 找并自动收录
lumen websearch 飞书 --url https://flathub.org/apps/com.bytedance.Feishu   # 带参考链接搜索
lumen websearch --list              # 查看搜索记录与处理状态
lumen websearch --status 3          # 查看某条搜索的结果
lumen websearch --resolve 3 --pick 0     # 确认候选并导入第 0 个候选
lumen websearch --resolve 3 --url https://example.com/foo_1.0_amd64.deb     # 按链接直接导入
lumen websearch --retry 3           # 重新搜索
lumen app                           # 打开桌面窗口（独立应用窗口，不用记域名）
lumen app --install-launcher        # 把「Lumen 应用商店」加入应用菜单
lumen app --remove-launcher         # 移除桌面入口
```

通用参数：每个子命令都支持 `--server URL`；`doctor --json` 可输出机器可读诊断。

客户端环境变量：

| 变量 | 说明 |
| --- | --- |
| `LUMEN_SERVER` | 服务端地址（未传 `--server` 时生效） |
| `LUMEN_CLIENT_ID` | 自定义上报标识（默认 `用户名@主机名`） |
| `LUMEN_NO_REPORT=1` | 关闭安装结果上报 |
| `LUMEN_NO_PKEXEC=1` | 需要管理员权限时不用 `pkexec`，改用 `sudo` |
| `LUMEN_DEBUG=1` | 安装异常时打印堆栈 |

客户端文件位置：下载缓存 `~/.cache/lumen/downloads/<slug>/`（含日志 `~/.cache/lumen/lumen.log`）；用户级安装目录 `~/.local/opt/lumen/<slug>`、命令链接 `~/.local/bin/`、菜单入口 `~/.local/share/applications/lumen-<slug>.desktop`；Lumen 自身桌面入口 `~/.local/share/applications/lumen-store.desktop`、图标 `~/.local/share/icons/hicolor/scalable/apps/lumen-store.svg`。

### 自动选择安装包的规则

1. 先按**本机架构**过滤（`x86_64/amd64 → amd64`，`aarch64/arm64 → arm64`，`armv7/armhf → armhf`，未知架构默认用 `amd64` 资源）。
2. 再按**发行版家族**给出格式优先级，并跳过本机缺少工具支撑的格式：
   - Debian / Ubuntu 系：`deb → flatpak → appimage → archive`
   - Fedora / RHEL 系：`rpm → flatpak → appimage → archive`
   - Arch 系：`pkg → flatpak → appimage → archive`
   - 未知系统：`flatpak → appimage → archive → deb → rpm`
3. 同一格式下按文件名启发式加减分（如 `Debian12`、`Ubuntu22.04`、`el8` 等发行版匹配加分；`musl` 加分；`no-web`、`sciter`、`unsigned`、`debug` 等减分；带 `.AppImage` 后缀略加分）。
4. 如果本机没有 `flatpak`，Flatpak 资源会被跳过并明确提示（例如仅提供 Flatpak 的 Firefox 会提示先安装 `flatpak`）。

### 下载、校验与安装

| 格式 | 校验 | 安装方式 |
| --- | --- | --- |
| `deb` | GitHub `digest` 的 SHA-256 | `apt-get install -y <文件>`（自动补齐依赖），无 `apt-get` 时退回 `dpkg -i`；非 root 时经 `pkexec` 或 `sudo` 提权 |
| `rpm` | SHA-256 | 依次尝试 `dnf` / `yum` / `zypper` 安装，最后 `rpm -Uvh` |
| `pkg` | SHA-256 | `pacman -U --noconfirm` |
| `flatpak` | 由 Flatpak 校验 Flathub 仓库 GPG 签名 | `flatpak install --user --noninteractive --from <flatpakref>` |
| `appimage` | SHA-256 | 复制到 `~/.local/bin/<slug>.AppImage`（0755）并创建菜单入口 |
| `archive`（tar.gz/xz/zst 等） | SHA-256 | 解压到 `~/.local/opt/lumen/<slug>`，自动识别主程序（参考包内 `.desktop` 的 `Exec`、ELF/`#!` 文件、目录层级与名称评分，忽略 `lib/`、`share/` 等辅助目录），软链到 `~/.local/bin/<二进制名>`，失败/被占用时改用 `<slug>` 或 `<slug>-lumen`，并创建菜单入口；`.tar.zst` 需要系统有 `tar` 与 `zstd` |

下载特性：

- 支持 **HTTP Range 断点续传**：中断后保留 `.part` 文件，重新执行同一命令会从断点继续；只有校验通过且大小完全匹配才会转正。
- **SHA-256 校验失败**会删除被篡改/损坏的文件并中止安装，不会触碰系统；上游无摘要时给出明确警告（Flatpak 资源由 Flatpak 自行验签）。
- 归档解压使用安全过滤（拒绝绝对路径、`..` 越界与指向外部的符号链接）；覆盖升级先解压到暂存目录，旧版本保留到替换成功为止，升级包损坏时原有版本不受影响。
- 每次安装成功或失败都会 `POST /api/install-events` 上报（应用、版本、资源、格式、状态、失败原因、`client_id`、`client_os`），在网页「同步与安装动态」中可见。

---

## 数据源与同步

| 来源 | 抓取内容 | 说明 |
| --- | --- | --- |
| GitHub Releases | `https://api.github.com/repos/{repo}/releases/latest` | 使用 `If-None-Match` 条件请求减少配额消耗；解析 `assets[]` 的 `name/size/digest/browser_download_url/download_count`，按扩展名归类为 `deb/rpm/pkg/appimage/archive`，自动排除 macOS/Windows/Android/BSD/源码/符号表等非 Linux 资源；`digest` 的 `sha256:...` 作为校验值 |
| Flathub | `https://flathub.org/api/v2/appstream/{app_id}?locale=zh-CN`、`/api/v2/stats/{app_id}`、AppStream 图标 | 取稳定版中的最新版本作为当前版本，生成指向 `https://dl.flathub.org/repo/appstream/{app_id}.flatpakref` 的 `flatpak` 资源，校验方式标为 GPG 签名；同时更新安装量、图标与版本说明 |
| 官方渠道（vendor） | Cursor：`https://www.cursor.com/api/download?platform=linux-x64|linux-arm64&releaseTrack=stable`；WorkBuddy：`https://www.codebuddy.cn/v2/update?platform=workbuddy-linux-{x64,arm64}-{deb,rpm}` | 直接调用厂商 JSON 更新接口，归一化为 `deb/rpm/appimage` 资源；WorkBuddy 的 `sha256hash` 作为 SHA-256 校验值，Cursor 接口未提供摘要时明确标注并在安装前警告 |

同步行为：

- 同步任务在后台线程池中并发抓取，主线程顺序落库，每个应用的版本与资源在单个事务里原子替换（`is_current`）。
- 每个应用记录当前/上一版本与发布时间；发布新版本时网页「最近更新」会出现 `new` / `update` 标记。
- 每次同步（手动 / 启动 / 定时）都写入 `sync_runs`：状态 `ok` / `partial` / `error`、成功/失败应用数、`changes`（新应用、新版本）和 `errors`（逐个应用的中文原因）。
- 「资源管理器」只展示当前版本（`is_current=1`）的资源，并实时统计 SHA-256 校验数与签名校验数。

内置目录共 53 款应用（17 个 GitHub 来源 + 34 个 Flathub 来源 + 2 个官方渠道来源），定义在 `server/catalog.py`，包含中英文名称、分类、中文简介与描述的策展字段；向目录中追加条目后重启即可纳入同步。

已收录的中文应用：微信、QQ、钉钉、WPS Office、腾讯会议、百度网盘、网易云音乐、迅雷（均来自 Flathub，由官方或社区维护的 Flatpak 构建）；Telegram 桌面版同样在列。

官方渠道（`source="vendor"`）用于不在 GitHub Releases / Flathub 上发布的应用：`server/sources.py` 中的 `fetch_vendor` 按 `source_ref` 分派到 `fetch_cursor`（www.cursor.com/api/download）与 `fetch_workbuddy`（www.codebuddy.cn/v2/update），返回与其他来源一致的归一化结构（版本、直链、架构、SHA-256，若接口提供）。

直链导入（`source="direct"`）用于全网搜索时提交的安装包链接（deb / rpm / AppImage / pkg / 归档包）：`fetch_direct` 只识别文件名里的格式、架构与版本号，保留这一条链接，不自动跟踪新版本。

---

## 全网搜索（搜索框右侧按钮）

探索页搜索框右侧有一个「全网搜索」按钮：本地目录搜不到时，点它就会让服务端去 **GitHub 与 Flathub** 找对应项目。**不需要额外的后端**——搜索记录直接写进现有的 SQLite（`web_searches` 表），由服务端后台线程完成搜索与导入，网页与客户端共用同一套 REST API。

```
点击「全网搜索」（POST /api/websearch）
        │  写入 web_searches 表，立即返回 202 + 搜索编号
        ▼
后台处理（WebSearchManager）
  1. 带链接（GitHub 仓库 / Flathub 页面 / 安装包直链）→ 直接识别并导入
  2. 先查本地目录（名称、slug、常见中文别名，如 微信→wechat）→ 已收录直接返回安装命令
  3. 全网搜索：Flathub 搜索接口 + GitHub 仓库搜索（内置常见中文名英文别名），
     并对 GitHub 候选检查最新 Release 是否带 Linux 安装包
  4. 评分与决策：
     · 高置信度（Flathub 命中，或 GitHub 仓库名匹配 + stars≥50 + 有 Linux 包）→ 自动导入
     · 有候选但不确定 → 弹窗里逐个列出，点「导入」即可
     · 没找到 → 可以粘贴官网 / 仓库 / 安装包链接直接导入
  5. 导入到 apps 表（分类「全网搜索」，来源 github / flathub / direct）并立即同步一次，
     拿到版本、下载链接与校验信息；之后随常规 30 分钟定时同步持续跟踪更新
```

要点：

- **记录持久化**：`web_searches` 表保存关键词、链接、提交者标识、状态、候选列表（JSON）、结果应用 `resolved_slug`、时间戳；重启不丢失。旧版本的 `wishes` 表会在启动时自动迁移过来。
- **不会误收**：自动导入只接受确有 Linux 安装包的稳定项目；GitHub 搜索按仓库名匹配，名称仅部分包含关键词的插件 / 衍生项目只会进入候选。附上官网 / GitHub / Flathub 链接可直接跳过猜测。
- **反滥用**：同一客户端（`client_id` 或 IP）10 分钟内最多触发 8 次全网搜索；相同关键词的未完成搜索不会重复创建。
- **接口**：`GET /api/websearch`（`status`、`since`、`limit`）、`GET /api/websearch/{id}`、`POST /api/websearch`（`{"query": "...", "url": "可选", "note": "可选", "client_id": "可选"}`）、`POST /api/websearch/{id}/resolve`（`{"candidate_index": 0}` 或 `{"url": "..."}`）、`POST /api/websearch/{id}/retry`、`POST /api/websearch/{id}/dismiss`。`GET /api/status` 的 `websearch` 字段汇总数量。
- **网页**：搜索框右侧「全网搜索」→ 结果弹窗，展示搜索进度、已收录/已导入结果与安装命令、候选列表（匹配度、来源、Linux 安装包格式）与「按链接导入」。
- **客户端**：`lumen websearch <关键词>` 会提交并轮询直到出结果；已收录/已导入直接打印 `lumen install <slug>`；候选可 `--resolve <ID> --pick <序号>`；`lumen install` 找不到应用时也会提示用 `lumen websearch`。

### 本地任务：抓取搜索记录并补充目录

搜索记录存在服务端，本地任务负责把「搜过但还没进目录」的关键词整理出来，交给维护者补进 `server/catalog.py`：

```bash
python3 scripts/search_digest.py                              # 读取 http://127.0.0.1:8787，打印 Markdown 清单
python3 scripts/search_digest.py --out ~/search-digest.md     # 写入文件
python3 scripts/search_digest.py --since 2026-12-30T00:00:00Z # 只看新记录
python3 scripts/search_digest.py --data-dir data              # 不走 HTTP，直接读本地 SQLite
```

清单包含：待补充关键词（按搜索次数排序）、每个关键词的候选项目（来源、仓库/应用 ID、stars、Linux 安装包格式、匹配度、简介）以及可直接粘贴进 `CATALOG` 的 `_gh(...)` / `_fh(...)` 目录草稿。

`deploy/install-service.sh` 会同时安装 `lumen-digest.timer`：每小时自动运行一次，把清单写到 `~/.local/share/lumen-store/search-digest.md`（系统级安装为 `/var/lib/lumen-store/search-digest.md`）。也可以挂到自己的 cron：

```cron
17 * * * * cd /path/to/lumen-store && /usr/bin/python3 scripts/search_digest.py --out ~/.local/share/lumen-store/search-digest.md
```

---

## REST API

所有 JSON 响应为 UTF-8（`ensure_ascii=false`），错误格式统一为 `{"error": {"code": "...", "message": "中文说明"}}`，并带 CORS 头。

| 方法与路径 | 说明 |
| --- | --- |
| `GET /api/health` | 健康检查 |
| `GET /api/status` | 服务概览：应用数、资源数、校验覆盖率、最近更新数、同步状态、上次同步、来源统计 |
| `GET /api/apps` | 应用列表，参数 `q`、`category`、`source`、`sort=featured|updated|popular|name|new`、`limit`、`offset`；返回 `items/total/facets` |
| `GET /api/apps/{slug}` | 应用详情：应用信息、全部当前资源（含 ID、SHA-256、校验方式）、最近 8 个版本 |
| `GET /api/resources` | 资源列表，参数 `q`、`source`、`kind`、`arch`、`category`、`app`、`sort=recent|name|size_desc|size_asc`、`limit`、`offset`；返回 `items/stats/facets` |
| `GET /api/updates` | 最近更新（按发布时间倒序，含 `new` / `update` 变更标记与近 7 天数量），支持 `limit`、`offset` |
| `GET /api/activity` | 同步记录与安装事件（`sync_runs`、`installs`、`totals`），支持 `limit` |
| `GET /api/icon/{slug}` | 应用图标（缓存到 `data/icons/`，缺失时返回品牌色字母 monogram SVG） |
| `POST /api/sync` | 立即触发同步：新任务返回 `202`，已在运行返回 `200`；配置了 `LUMEN_ADMIN_TOKEN` 时需 `X-Admin-Token` |
| `POST /api/install-events` | 客户端上报安装事件，返回 `201` |
| `GET /api/websearch` | 全网搜索记录与统计，参数 `status`、`since`、`limit`；返回 `items/total/stats`（本地任务按 `since` 增量拉取） |
| `GET /api/websearch/{id}` | 单条搜索详情（状态、说明、候选列表、结果应用） |
| `POST /api/websearch` | 触发全网搜索，新建返回 `202`（相同关键词的未完成搜索返回 `200` 并带回原记录）；字段 `query`（必填）、`url`、`note`、`client_id` |
| `POST /api/websearch/{id}/resolve` | 确认候选或按链接导入：`{"candidate_index": 0}` 或 `{"url": "GitHub / Flathub / 安装包直链"}` |
| `POST /api/websearch/{id}/retry` | 重新搜索 |
| `POST /api/websearch/{id}/dismiss` | 忽略该条记录 |
| `GET /install.sh` | 输出客户端一键安装脚本（内嵌当前访问地址） |
| `GET /client/lumen.py` | 下载单文件客户端 |
| `GET /` 及静态路径 | 网页管理端（`web/index.html`、`web/app.js`、`web/styles.css` 等） |

示例：

```bash
curl -s http://127.0.0.1:8787/api/apps/obsidian | python3 -m json.tool | head -40
curl -s 'http://127.0.0.1:8787/api/resources?kind=appimage&arch=amd64&sort=recent&limit=5'
curl -s -X POST http://127.0.0.1:8787/api/sync -H 'Content-Type: application/json' -d '{"trigger":"manual"}'
```

---

## 网页管理端

纯 HTML/CSS/原生 JS 单页应用（无构建步骤），字体 Manrope / Space Grotesk 自托管、中文回退 Noto Sans SC；支持桌面与移动端。

- **探索**：主视觉 + 自动轮播的编辑精选应用（每 8 秒切换，鼠标悬停/聚焦暂停，`prefers-reduced-motion` 下不轮播）、来源/分类组合筛选、排序、卡片网格、首同步进度占位。
- **最近更新**：按发布时间列出新上架与新版本，标记 `全新` / `更新`，支持「加载更多」与直接打开详情抽屉。
- **全网搜索**：探索页搜索框右侧的「全网搜索」按钮，点击后用弹窗展示搜索进度与结果；命中本地目录或自动导入后直接给出安装命令，多个候选时逐个展示匹配度、来源与 Linux 安装包格式，一键导入或按链接导入。
- **资源管理器**：统计卡片（资源数、总下载体积、SHA-256 / 签名校验覆盖）、关键词搜索（防抖并保留输入焦点）、格式/架构/来源/分类筛选、排序、分页，每行可复制下载地址。
- **同步与安装动态**：同步引擎状态、下次同步时间、GitHub 配额、同步历史（耗时、成功/失败、变更与逐条错误）、客户端安装事件流。
- **应用详情抽屉**：简介、版本、官网/仓库、版本说明（轻量 Markdown 渲染）、历史版本、下载资源列表（复制链接 / 直接下载）、安装引导与 API 地址复制。
- **安装弹窗**：两步引导（`curl -fsSL <当前地址>/install.sh | bash` 与 `lumen install <slug>`），支持一键复制并跳转到该应用的资源列表。

界面截图见 `docs/screens/`：`explore.png`、`websearch.png`、`updates.png`、`resources.png`、`activity.png`、`drawer.png`、`install-modal.png` 以及对应 `*-full.png` 与移动端 `mobile-*.png`。

---

## 项目结构

```
lumen-store/
├── server/                 # 服务端（Python 标准库，无第三方依赖）
│   ├── main.py             # 入口：python3 -m server.main
│   ├── config.py           # 配置与环境变量
│   ├── catalog.py          # 53 款应用的策展目录
│   ├── sources.py          # GitHub Releases / Flathub / 官方渠道 / 直链抓取，全网搜索适配，资源分类与架构归一化
│   ├── database.py         # SQLite 表结构、原子落库、搜索记录（web_searches）
│   ├── sync.py             # 同步调度、图标缓存、单应用即时同步
│   ├── websearch.py        # 全网搜索：本地匹配、Flathub/GitHub 搜索评分、自动导入与候选确认
│   └── api.py              # REST API + 静态资源 + install.sh
├── web/                    # 网页管理端 + PWA（index.html / app.js / styles.css / manifest.webmanifest / sw.js / icons/ / favicon.svg / fonts/）
├── client/
│   └── lumen.py            # 单文件 Linux 客户端（下载、校验、安装、上报、app 桌面入口）
├── tests/
│   ├── server_checks.py    # 服务端接口与数据层检查
│   ├── client_e2e.py       # 客户端端到端测试（本地夹具，无需外网）
│   └── ui_e2e.mjs          # 浏览器端到端测试（无依赖 CDP 驱动 headless Chrome，并输出截图）
├── scripts/
│   └── search_digest.py    # 本地任务：汇总全网搜索记录 → 待补充软件清单（catalog 草稿）
├── docs/screens/           # 界面截图
├── deploy/                 # 常驻部署：lumen-store.service / lumen-digest.{service,timer} / install-service.sh / Dockerfile / docker-compose.yml
├── .github/workflows/      # pages.yml：push main 自动把 site/ 发布到 GitHub Pages
├── site/                   # 官网静态站（中文 / en / llms.txt / sitemap / robots）
├── data/                   # 运行时数据（lumen.db、icons/）
└── README.md
```

---

## 测试

```bash
# 1) 客户端端到端（推荐先跑；自建夹具 HTTP 源 + 隔离服务 + 隔离 HOME，不访问外网、不改本机）
python3 tests/client_e2e.py

# 2) 浏览器端到端（需服务已在 8787 运行，以及本机 headless Chrome；顺便刷新 docs/screens/*.png）
node tests/ui_e2e.mjs --url http://127.0.0.1:8787 --screens docs/screens

# 3) 服务端接口检查（自建隔离实例，不触碰真实数据目录；覆盖 API、错误码、权限、CORS、静态资源）
python3 tests/server_checks.py
```

- `client_e2e.py` 覆盖 63 项检查：doctor / show / list / search、`websearch` 全网搜索与记录列表、未收录安装提示、dry-run 零副作用、归档与 AppImage 安装、SHA-256 校验失败保护、断点续传（Range 请求与 `.part` 清理）、`lib/` 辅助可执行文件忽略、覆盖升级、损坏升级包不破坏旧版本、错误提示、`install.sh` 一键安装与配置读取、桌面入口自动创建与 `lumen app` 打印地址/无图形环境/移除入口、安装事件上报。
- `server_checks.py` 覆盖 59 项检查：健康与统计、应用列表/搜索/分类/来源筛选、详情与资源排序及校验标注、资源多条件筛选/排序/分页/统计、最近更新与动态、安装事件上报与字段收敛、管理令牌保护、全网搜索创建/本地命中/直链导入/候选确认/忽略/增量拉取/统计与 404、静态页面与 `install.sh` / 客户端分发、PWA 清单 / Service Worker / 图标、monogram 图标回退、路径穿越防护、CORS。
- `ui_e2e.mjs` 覆盖 54 项检查：探索页轮播/筛选/搜索、PWA 清单与安装按钮、Service Worker 注册、抽屉、安装弹窗、Esc 与遮罩关闭、资源页统计/分页/格式筛选/搜索保焦点、最近更新加载更多、搜索框右侧全网搜索按钮与结果弹窗（空关键词提示、已收录结果、Esc 关闭）、动态页、移动端（390×844）无横向溢出、控制台零报错与零失败请求。

---

## 已知限制与注意事项

1. **GitHub API 限流**：未认证请求每小时 60 次。首次同步 17 个 GitHub 来源够用，但如果在 1 小时内反复重启/手动同步（已加 `LUMEN_SYNC_ON_START_GRACE` 默认 10 分钟宽限以减少重启触发），会返回速率上限错误，此时同步状态为 `partial`，Flathub 应用照常更新，已有数据保持不变，网页「同步与安装动态」会显示每个失败应用的原因与重置时间。**建议配置 `GITHUB_TOKEN`**（认证后 5000 次/小时），或调大 `LUMEN_SYNC_INTERVAL`。
2. **Flatpak 应用依赖本机 `flatpak`**：Firefox、GIMP 等仅提供 Flatpak 资源。未安装 `flatpak` 时客户端会明确提示先安装；安装后重新执行即可。
3. **下载速度取决于上游网络**：本轮开发环境访问 GitHub 资源域名极慢（约 7 KB/s），因此真实大文件下载未在开发环境完整跑完；下载/续传/校验/安装链路由 `tests/client_e2e.py` 用本地夹具完整验证，真实资源数据（名称、地址、大小、SHA-256）来自上游实时同步。在正常网络下直接执行 `lumen install <slug>` 即可。
4. **`deb/rpm/pkg/flatpak` 的实际安装未在本机执行**（开发环境无免密提权且为避免修改本机系统），仅验证了 `--dry-run` 计划与命令生成；`archive` 与 `appimage` 的用户级安装已实测。首次真实安装系统包时若弹窗要求管理员密码属于正常现象。
5. **仅支持 tar 系归档**：`.zip` 资源会提示改用 DEB/RPM/AppImage/tar 归档；`.tar.zst` 需要 `zstd` 命令。
6. **无卸载命令**：归档/AppImage 可手动删除 `~/.local/opt/lumen/<slug>`、`~/.local/bin/<slug>`（或 `<slug>.AppImage`）与 `~/.local/share/applications/lumen-<slug>.desktop`；deb/rpm/pkg/flatpak 请使用对应包管理器卸载。
7. **单机单进程**：数据存于本地 SQLite（WAL），不支持多实例共享同一数据目录；管理端触发同步在配置了 `LUMEN_ADMIN_TOKEN` 后需带令牌。
8. **全网搜索的范围**：自动搜索使用 Flathub 与 GitHub 的公开检索接口，不爬取任意官网；GitHub 搜索受令牌配额影响（未配置 `GITHUB_TOKEN` 时 10 次/分钟），只对高置信度且带 Linux 安装包的项目自动导入。未覆盖的软件可粘贴官网 / 仓库 / Flathub / 安装包直链直接导入；搜索记录会落库，由本地任务（`scripts/search_digest.py` / `lumen-digest.timer`）汇总成清单，再由维护者补进 `server/catalog.py`。直链导入的应用不会自动跟踪新版本；网页端导入的应用存在各自部署的数据库里，不会自动回写 `catalog.py`。
