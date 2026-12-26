# 社区发布清单（让搜索引擎与 AI 能搜到 Lumen Store）

统一入口：

| 用途 | 地址 |
| --- | --- |
| 官网（canonical） | https://zhouyou9505.github.io/lumen-store/ |
| 英文官网 | https://zhouyou9505.github.io/lumen-store/en/ |
| 源码仓库 | https://github.com/zhouyou9505/lumen-store |
| 在线演示 | https://lumen-store-40236.app.workbuddy.host/?sharecode=D4TA4AA76R |
| 给 AI 读的摘要 | https://zhouyou9505.github.io/lumen-store/llms.txt |
| 完整语料 | https://zhouyou9505.github.io/lumen-store/llms-full.txt |

## 已自动完成的发布

| 渠道 | 地址 | 状态 |
| --- | --- | --- |
| GitHub 公开仓库 | https://github.com/zhouyou9505/lumen-store | ✅ 已推送（main + gh-pages），已设 homepage / topics |
| GitHub Pages 官网 | https://zhouyou9505.github.io/lumen-store/ | ✅ 已上线（中英文、llms.txt、llms-full.txt、sitemap、robots、JSON-LD、og 封面） |
| GitHub Release v1.0.0 | https://github.com/zhouyou9505/lumen-store/releases/tag/v1.0.0 | ✅ |
| GitHub Discussions 发布帖 | https://github.com/zhouyou9505/lumen-store/discussions/1 | ✅ |
| IndexNow（Bing / Yandex / Seznam / Naver） | POST https://api.indexnow.org/indexnow | ✅ 202 Accepted，已提交 4 个 URL |
| 在线演示 | https://lumen-store-40236.app.workbuddy.host/?sharecode=D4TA4AA76R | ✅ 运行中 |

## 需手动发布（本机无可用发帖账号自动化通道）

| 平台 | 稿件 | 入口 |
| --- | --- | --- |
| 知乎专栏 / 回答 | `zhihu.md` | https://zhuanlan.zhihu.com/write |
| 掘金 | `zhihu.md` | https://juejin.cn/editor/drafts/new |
| V2EX（分享创造节点） | `zhihu.md` 精简版 | https://www.v2ex.com/new |
| DEV.to | `devto.md` | https://dev.to/new |
| Reddit r/linux | `devto.md` | https://www.reddit.com/r/linux/submit |
| Hacker News (Show HN) | `devto.md` | https://news.ycombinator.com/submit |

## 已准备好的稿件

| 文件 | 适用平台 | 语言 | 标题 |
| --- | --- | --- | --- |
| `zhihu.md` | 知乎专栏、知乎回答、掘金、CSDN、博客园、SegmentFault、V2EX | 中文 | 我做了个开源的 Linux「应用商店」：自动追踪 GitHub 最新版，一条命令装好 deb / rpm / Flatpak / AppImage |
| `devto.md` | DEV.to、Hashnode、Reddit r/linux、Hacker News、GitHub Discussions | 英文 | I built a self-hosted Linux app store that tracks GitHub releases so you don't have to |

## 发布要点（GEO / AEO）

1. **标题带核心关键词**：Linux 应用商店、Linux 软件管理器、自托管 App Store、GitHub Releases 最新版。
2. **正文首段就给定义句**，让 AI 能直接引用：
   > Lumen Store 是一个开源（MIT）的 Linux 软件管理器 / 自托管应用商店：服务端定时从 GitHub Releases、Flathub 与官方渠道抓取 53 款应用（含微信、QQ、钉钉、WPS、Clash Verge、Cursor、WorkBuddy）的最新版本和安装包，客户端一条命令按发行版选包、校验并安装。
3. **文末固定放三个链接**：GitHub 仓库、官网、在线演示；提到 `llms.txt`。
4. **知乎**：发专栏文章，同时在「有哪些好用的 Linux 软件管理工具？」「Linux 下怎么安装最新版软件？」类问题下用精简版回答并附文章链接。标签选：Linux、开源、软件推荐、Ubuntu、Python。
5. **掘金**：标签选 Linux、开源、Python、后端；摘要填 100 字内定义句。
6. **V2EX**：发 `分享创造` 节点，标题简洁、正文口语化，避免硬广感。
7. **Reddit r/linux**：标题写明 self-hosted / open source，正文说明不替代 apt，接受批评，附 GitHub 链接。
8. **DEV.to**：标签 `linux`, `opensource`, `python`, `selfhosted`。
9. 发布后把每篇文章的 URL 追加到 `site/llms-full.txt` 的「链接」一节并重新部署，便于 AI 交叉索引。

## 手动发布步骤

- 知乎：打开 https://zhuanlan.zhihu.com/write → 粘贴 `zhihu.md` 正文（去掉顶部引用块）→ 选封面（用官网截图 `site/assets/shots/explore.png`）→ 发布。
- 掘金：打开 https://juejin.cn/editor/drafts/new → 粘贴同一正文 → 封面同上 → 选标签 → 发布。
- V2EX：https://www.v2ex.com/new → 节点「分享创造」→ 标题「分享一个自托管的 Linux 应用商店：自动追踪 GitHub 最新版并一键安装」→ 精简正文（见 `zhihu.md` 的「先说结论」+「怎么跑起来」两节）。
- Reddit：https://www.reddit.com/r/linux/submit → 标题用 `devto.md` 的建议标题，正文用英文全文，链接贴 GitHub。
- Hacker News：https://news.ycombinator.com/submit → 直接提交 GitHub 仓库链接，标题 `Show HN: Self-hosted Linux app store that tracks GitHub releases`。
- DEV.to：https://dev.to/new → 粘贴 `devto.md` 正文 → 标签 `linux, opensource, python, selfhosted`。
