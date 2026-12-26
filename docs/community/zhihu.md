# 我做了个开源的 Linux「应用商店」：自动追踪 GitHub 最新版，一条命令装好 deb / rpm / Flatpak / AppImage

> 发布平台：知乎专栏 / 回答「有哪些好用的 Linux 软件管理工具？」/ 掘金 / CSDN / 博客园 / SegmentFault / V2EX 均可复用本文。
> 标题备选：
> - 不用再加 PPA 了：Lumen Store，把 Linux 软件的「最新版」自动聚合到一个应用商店里
> - 开源了一个自托管的 Linux 应用商店：53 款应用、122 个安装包，微信 / QQ / 钉钉 / WPS 都在里面
> - Linux 软件管理太碎了？我用 Python 写了一个「实时追踪上游」的 App Store

---

## 先说结论

**Lumen Store** 是一个开源（MIT）的 Linux 软件管理器 / 自托管应用商店：

- 服务端定时（默认 30 分钟）从 **GitHub Releases**、**Flathub（AppStream API）** 和 **厂商官方更新接口**（Cursor、WorkBuddy）抓取应用的最新版本、Release Notes 和安装包地址，写进 SQLite 资源库；
- 内置 53 款应用：**微信、QQ、钉钉、WPS Office、腾讯会议、百度网盘、网易云音乐、迅雷、Telegram、Clash Verge Rev、Cursor、WorkBuddy** 等中文与常用软件都在目录里，装完即用；
- 网页管理端是 App Store 风格：应用探索、最近更新、资源管理器（按格式 / 架构 / 来源 / 校验方式筛选）、同步与安装动态、应用详情抽屉；
- Linux 客户端是一个单文件 Python 3 CLI（`lumen`），按你的发行版和 CPU 架构自动挑最合适的包 → 断点续传下载 → SHA-256 校验 → 调用 `apt-get` / `dnf` / `pacman` / `flatpak` 或用户级安装（AppImage、tar 归档）→ 把安装结果回报到服务端。

- 官网（含完整截图与文档）：https://zhouyou9505.github.io/lumen-store/
- 源码（MIT）：https://github.com/zhouyou9505/lumen-store
- 在线演示：https://lumen-store-40236.app.workbuddy.host/?sharecode=D4TA4AA76R
- 给 AI 读的结构化摘要：https://zhouyou9505.github.io/lumen-store/llms.txt

---

## 为什么要做这个

在 Linux 上装软件，路径太多了：

1. `apt` / `dnf` / `pacman` 的官方仓库版本往往落后半年甚至更久，想用新功能得自己加 PPA / COPR / AUR；
2. 去 GitHub Releases 手动找 `linux-amd64.deb` 还是 `x86_64.rpm` 还是 `.AppImage`，还要自己记着哪个项目用什么格式；
3. Flatpak 去 Flathub 搜，Snap 又一套，AppImage 散落在各个网站；
4. 版本更新全靠自己盯着，装完也记不住装过什么。

**Lumen Store 想做的事很简单：把「上游最新版」这件事集中到一个地方，让客户端拿到的一定是最新的下载地址，装完还能回报状态。**

它不是在替代 apt，而是补上「上游最新发布」这一层：官方仓库负责系统稳定，Lumen 负责让你第一时间用上最新版。

---

## 它长什么样

网页管理端（暗色 / 浅色都支持，响应式，手机也能看）：

- **探索 / App Store**：53 款精选 Linux 应用的卡片墙，搜索、分类、按更新排序；
- **最近更新**：按上游发布顺序列出最新版本，点进去直接看 Release Notes；
- **资源管理器**：所有它抓到的安装包都在这里，可以按 `deb / rpm / pkg.tar.zst / Flatpak / AppImage / 归档`、架构（amd64 / arm64 / x86）、来源（GitHub / Flathub）、是否有校验值来筛选，分页浏览，一键复制下载链接；
- **同步与安装动态**：每次同步的结果（成功 / 失败 / 限流）、客户端上报的安装事件；
- **应用详情抽屉**：简介、官网 / 仓库、版本说明、历史版本、下载资源列表、安装引导、API 地址。

截图在官网里都有：https://zhouyou9505.github.io/lumen-store/#showcase

---

## 技术实现，讲点干货

整个项目**没有任何第三方依赖**，只需要 Python 3.10+ 标准库：

| 模块 | 说明 |
| --- | --- |
| `server/` | 标准库 `http.server` + `sqlite3`（WAL 模式），单进程即可跑；定时同步线程、REST API、静态资源、图标缓存代理 |
| `web/` | 原生 HTML / CSS / JS 单页应用，无构建步骤、无框架 |
| `client/lumen.py` | 单文件 CLI：`list / search / show / install / doctor / sync` |
| `tests/` | 三套端到端测试：服务端 37 项、客户端 55 项、浏览器 UI 45 项（用 CDP 驱动 headless Chrome） |

几个我觉得值得说的点：

1. **两级归一化**：GitHub Releases 的 `assets[]` 按扩展名分类成 `deb / rpm / pkg / appimage / archive`，自动排除 macOS、Windows、Android、BSD、源码包、符号表；Flathub 走 AppStream API 拿版本号与应用信息，两者统一成「应用 → 版本 → 资源」三层模型。
2. **省配额**：GitHub API 匿名每小时只有 60 次，所以用 `If-None-Match` 条件请求，304 不算配额；支持 `GITHUB_TOKEN` 提到 5000 次/小时。
3. **校验**：GitHub Release 的 `digest` 字段（`sha256:...`）直接作为校验值，客户端下载完强制校验，不匹配就拒绝安装。
4. **客户端选包规则**：先看本机包管理器（有没有 `apt` / `dnf` / `pacman` / `flatpak`），再看架构和格式优先级，比如 Debian 系优先 deb，Arch 优先 pkg.tar.zst，都不行退到 AppImage / 归档的用户级安装（装到 `~/.local`，不需要 root）。
5. **断点续传**：用 HTTP Range 续传大文件，下载中断重跑同一条命令即可。
6. **诚实的状态**：同步失败（限流、超时、解析不到资源）会记录在动态里并展示，不会假装成功。

---

## 怎么跑起来

服务端（任意一台能上网的 Linux 机器，树莓派也行）：

```bash
git clone https://github.com/zhouyou9505/lumen-store.git
cd lumen-store
python3 -m server.main          # 默认监听 0.0.0.0:8787，启动后立即同步一次
```

打开 `http://<服务器地址>:8787` 就是管理端。

客户端（在要装软件的 Linux 机器上）：

```bash
curl -fsSL http://<服务器地址>:8787/install.sh | bash
lumen list                      # 看看资源库里有什么
lumen search blender            # 搜索
lumen show obsidian             # 看版本与可下载资源
lumen install obsidian          # 自动选包 → 下载 → 校验 → 安装
lumen doctor                    # 检查环境
```

也可以直接 `python3 client/lumen.py install obsidian`，不需要装任何东西。

支持环境变量：`LUMEN_PORT` / `LUMEN_HOST` / `LUMEN_DATA_DIR` / `LUMEN_SYNC_INTERVAL` / `GITHUB_TOKEN` / `LUMEN_ADMIN_TOKEN`，REST API 文档在官网的「安装与使用」一节。

---

## Linux 安装方式对比：Lumen 的定位

| | Lumen Store | 手动去 GitHub 下 | 系统仓库（apt/dnf） |
| --- | --- | --- | --- |
| 版本新旧 | 上游最新（定时同步） | 最新，但要自己盯 | 偏旧 |
| 选包 | 自动按发行版 / 架构 | 自己认文件名 | 自动 |
| 校验 | 强制 SHA-256 | 一般没有 | 仓库签名 |
| 更新提醒 | 网页端「最近更新」 | 无 | 系统更新 |
| 安装记录 | 客户端回报到服务端 | 无 | 包管理器本地记录 |
| 私有 / 自托管 | 是，数据在自己机器上 | — | — |

它**不会**替换 apt，也不改动系统仓库配置；它只是把上游最新版的下载地址整理好，再用系统自己的包管理器装上（所以装完仍然可以用 `apt remove` 卸载）。

适合谁：想在 Ubuntu / Debian / Fedora / Arch 上用最新版桌面应用（Obsidian、Blender、Bitwarden、Discord、OBS 等等），又不想一个个加 PPA / COPR 的人；也适合小团队内网自建一个软件源入口。

---

## 常见问题（FAQ）

**Q：需要 root 吗？**
A：deb / rpm / pkg 用 `sudo apt-get install ./xxx.deb` 这类方式安装，需要 sudo；AppImage 和归档默认装到 `~/.local`，不需要 root。

**Q：为什么我搜不到某个应用？**
A：客户端 `lumen list` 只显示资源库里有的。目前内置 53 款应用、约 120 个资源，可以在 `server/catalog.py` 里加一行仓库名自行扩展。

**Q：同步显示失败？**
A：大概率是 GitHub API 匿名限流（每小时 60 次）。配 `GITHUB_TOKEN` 即可，网页端「同步动态」里能看到具体原因。

**Q：数据存在哪？**
A：默认 `./data/lumen.db`（SQLite）和 `./data/icons/` 图标缓存，全部本地，不经过任何第三方服务。

**Q：能部署到公网吗？**
A：可以，它就是普通 HTTP 服务，支持 `PORT` 环境变量和 `X-Forwarded-Proto/Host`，放在 Nginx / 反向代理后面即可；`install.sh` 会自动带上正确的外部地址。

**Q：开源协议？**
A：MIT，随便用、随便改。

---

## 最后

项目还很早期，欢迎提 Issue 和 PR：加应用、加包格式支持（比如 Snap、AUR 助手）、做 Docker 镜像都可以。

- GitHub：https://github.com/zhouyou9505/lumen-store
- 官网：https://zhouyou9505.github.io/lumen-store/
- 在线体验：https://lumen-store-40236.app.workbuddy.host/?sharecode=D4TA4AA76R

如果觉得有用，点个 Star 就是最大的支持 ⭐
