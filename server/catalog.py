"""Curated catalogue of Linux desktop software tracked by Lumen Store.

The catalogue is deliberately explicit: it tells the sync engine *where* to look
for fresh releases (a GitHub repository or a Flathub app id). Versions, download
URLs, checksums and icons always come from the live source during sync.

Fields:
    slug         stable, human-friendly id used by the web UI and the CLI
    source       "github" | "flathub"
    source_ref   "owner/repo" for GitHub, app-id for Flathub
    featured     hero ranking (1 = first hero slide); 0 = not featured
    icon_url     optional upstream icon; Flathub icons arrive via the API
"""
from __future__ import annotations

from typing import Any

GITHUB = "github"
FLATHUB = "flathub"
VENDOR = "vendor"
# 全网搜索时提交的安装包直链（无法从 GitHub Releases / Flathub 跟踪更新时使用）
DIRECT = "direct"

SIMPLE_ICONS = "https://cdn.simpleicons.org/{slug}/{color}"


def _gh(**item: Any) -> dict[str, Any]:
    item["source"] = GITHUB
    return item


def _fh(**item: Any) -> dict[str, Any]:
    item["source"] = FLATHUB
    return item


def _vd(**item: Any) -> dict[str, Any]:
    item["source"] = VENDOR
    return item


CATALOG: list[dict[str, Any]] = [
    # ─────────────────────────── GitHub Releases ───────────────────────────
    _gh(
        slug="obsidian", name="Obsidian", category="办公效率", featured=1, accent="#6C4BF4",
        source_ref="obsidianmd/obsidian-releases", publisher="Obsidian", license="专有软件（个人免费）",
        homepage="https://obsidian.md", icon_url=SIMPLE_ICONS.format(slug="obsidian", color="6C4BF4"),
        summary="用双向链接搭建你的第二大脑",
        description="Obsidian 把笔记保存为本地的纯文本 Markdown，离线可用、数据永远属于你。双向链接、关系图谱与 Canvas 白板，让零散想法逐渐长成可检索的知识网络。",
    ),
    _gh(
        slug="zed", name="Zed", category="开发工具", featured=2, accent="#1D1D1F",
        source_ref="zed-industries/zed", publisher="Zed Industries", license="GPL-3.0 / AGPL-3.0",
        homepage="https://zed.dev", icon_url=SIMPLE_ICONS.format(slug="zedindustries", color="111111"),
        summary="为速度与协作而生的高性能编辑器",
        description="Zed 由 Atom 与 Tree-sitter 原班团队用 Rust 打造，启动和输入都极其跟手。内置终端、LSP、多人实时协作与 AI 编辑能力，适合追求流畅体验的开发者。",
    ),
    _gh(
        slug="vscodium", name="VSCodium", category="开发工具", featured=0, accent="#1F9CF0",
        source_ref="VSCodium/vscodium", publisher="VSCodium", license="MIT",
        homepage="https://vscodium.com", icon_url=SIMPLE_ICONS.format(slug="vscodium", color="1F9CF0"),
        summary="不含遥测的开源代码编辑器",
        description="VSCodium 基于 VS Code 开源代码构建，移除了微软品牌与遥测组件。扩展生态、调试、远程开发能力一应俱全，同时把使用数据的决定权交还给你。",
    ),
    _gh(
        slug="neovim", name="Neovim", category="开发工具", featured=0, accent="#57A143",
        source_ref="neovim/neovim", publisher="Neovim", license="Apache-2.0",
        homepage="https://neovim.io", icon_url=SIMPLE_ICONS.format(slug="neovim", color="57A143"),
        summary="可扩展的现代 Vim 编辑器",
        description="Neovim 重构了 Vim 的架构，带来 Lua 配置、内置 LSP 与异步插件生态。既保留模态编辑的高效手感，也能通过插件组合成趁手的现代 IDE。",
    ),
    _gh(
        slug="helix", name="Helix", category="开发工具", featured=0, accent="#6C4DFF",
        source_ref="helix-editor/helix", publisher="Helix Editor", license="MPL-2.0",
        homepage="https://helix-editor.com", icon_url=SIMPLE_ICONS.format(slug="helix", color="6C4DFF"),
        summary="开箱即用的模态终端编辑器",
        description="Helix 受 Kakoune 启发，采用“先选后改”的编辑模型，并内置 LSP、语法树高亮与多光标。无需堆叠插件，解压即可获得接近 IDE 的终端编辑体验。",
    ),
    _gh(
        slug="appflowy", name="AppFlowy", category="办公效率", featured=0, accent="#22BDF3",
        source_ref="AppFlowy-IO/AppFlowy", publisher="AppFlowy", license="AGPL-3.0",
        homepage="https://appflowy.io",
        summary="可自托管的 Notion 式协作工作区",
        description="AppFlowy 把文档、数据库视图、看板与任务管理放在同一个本地优先的工作区里。界面清爽、数据可自托管，适合想摆脱云端锁定又需要结构化协作的团队与个人。",
    ),
    _gh(
        slug="zettlr", name="Zettlr", category="办公效率", featured=0, accent="#1F8A70",
        source_ref="zettlr/zettlr", publisher="Zettlr", license="GPL-3.0",
        homepage="https://www.zettlr.com", icon_url=SIMPLE_ICONS.format(slug="zettlr", color="1F8A70"),
        summary="面向学术写作的 Markdown 编辑器",
        description="Zettlr 围绕 Markdown 与 Zettelkasten 卡片盒方法设计，支持引用管理、Pandoc 导出与多语言拼写检查。写论文、长文与读书笔记时，可以让内容与参考文献井然有序。",
    ),
    _gh(
        slug="zellij", name="Zellij", category="开发工具", featured=0, accent="#FF5D5D",
        source_ref="zellij-org/zellij", publisher="Zellij", license="MIT",
        homepage="https://zellij.dev",
        summary="对新手友好的终端复用器",
        description="Zellij 提供开箱即用的窗格、标签、浮动窗口与布局，屏幕底部始终提示可用快捷键。支持 Web 终端与插件系统，是多任务终端工作区的现代替代品。",
    ),
    _gh(
        slug="lazygit", name="Lazygit", category="开发工具", featured=0, accent="#F05D23",
        source_ref="jesseduffield/lazygit", publisher="Jesse Duffield", license="MIT",
        homepage="https://github.com/jesseduffield/lazygit",
        summary="在终端里高效完成 Git 操作",
        description="Lazygit 把提交、暂存、变基、cherry-pick 与冲突解决变成清晰的终端面板操作。不用死记命令参数，也能直观地看清分支历史和每个改动。",
    ),
    _gh(
        slug="logseq", name="Logseq", category="办公效率", featured=0, accent="#4C6FFF",
        source_ref="logseq/logseq", publisher="Logseq", license="AGPL-3.0",
        homepage="https://logseq.com", icon_url=SIMPLE_ICONS.format(slug="logseq", color="4C6FFF"),
        summary="本地优先的大纲笔记与知识图谱",
        description="Logseq 以每日笔记和大纲块为核心，支持任务管理、白板与双向链接。所有内容以 Markdown 保存在本地，适合长期积累个人知识库。",
    ),
    _gh(
        slug="joplin", name="Joplin", category="办公效率", featured=0, accent="#1565C0",
        source_ref="laurent22/joplin", publisher="Joplin", license="AGPL-3.0 / MIT",
        homepage="https://joplinapp.org", icon_url=SIMPLE_ICONS.format(slug="joplin", color="1565C0"),
        summary="开源、可同步的 Markdown 笔记",
        description="Joplin 支持 Markdown 编辑、网页剪藏、端到端加密与多端同步，可对接 Nextcloud、Dropbox 等存储。笔记数据由你掌控，还能一键导出为标准格式。",
    ),
    _gh(
        slug="drawio", name="draw.io", category="办公效率", featured=0, accent="#F08705",
        source_ref="jgraph/drawio-desktop", publisher="JGraph", license="Apache-2.0",
        homepage="https://www.drawio.com", icon_url=SIMPLE_ICONS.format(slug="diagramsdotnet", color="F08705"),
        summary="离线可用的流程图与架构图工具",
        description="draw.io 桌面版让你离线绘制流程图、UML、网络拓扑与云架构图，图形库丰富并支持 Mermaid 导入。文件可保存到本地或主流云盘，不必担心格式锁定。",
    ),
    _gh(
        slug="rustdesk", name="RustDesk", category="网络工具", featured=0, accent="#1E5BFF",
        source_ref="rustdesk/rustdesk", publisher="RustDesk", license="AGPL-3.0",
        homepage="https://rustdesk.com", icon_url=SIMPLE_ICONS.format(slug="rustdesk", color="1E5BFF"),
        summary="可自托管的开源远程桌面",
        description="RustDesk 提供低延迟的远程控制、文件传输与剪贴板同步，开箱即可使用公共中继。你也可以部署自己的中继与 ID 服务器，让远程连接完全掌握在自己手里。",
    ),
    _gh(
        slug="localsend", name="LocalSend", category="实用工具", featured=0, accent="#00A8A0",
        source_ref="localsend/localsend", publisher="LocalSend", license="MIT",
        homepage="https://localsend.org", icon_url=SIMPLE_ICONS.format(slug="localsend", color="00A8A0"),
        summary="无需联网的局域网传文件工具",
        description="LocalSend 让手机、电脑在同一 Wi-Fi 下直接互传文件与文本，不经过任何云端服务器。跨平台、开源且传输全程加密，是 AirDrop 的开放替代方案。",
    ),
    _gh(
        slug="etcher", name="balenaEtcher", category="系统工具", featured=0, accent="#2D7FF9",
        source_ref="balena-io/etcher", publisher="Balena", license="Apache-2.0",
        homepage="https://etcher.balena.io",
        summary="把系统镜像安全写入 U 盘",
        description="balenaEtcher 用三步完成镜像烧录：选择镜像、选择存储设备、开始写入。写入后会逐字节校验，避免制作启动盘时损坏 SD 卡或 U 盘。",
    ),
    _gh(
        slug="ollama", name="Ollama", category="AI 工具", featured=0, accent="#141414",
        source_ref="ollama/ollama", publisher="Ollama", license="MIT",
        homepage="https://ollama.com", icon_url=SIMPLE_ICONS.format(slug="ollama", color="111111"),
        summary="一条命令在本地运行大语言模型",
        description="Ollama 把模型权重下载、量化推理与 API 服务打包成简单的命令行体验。内置 Llama、Gemma、Qwen 等模型库，可完全离线运行，也可通过兼容 OpenAI 的接口接入自己的应用。",
    ),

    _gh(
        slug="clash-verge-rev", name="Clash Verge Rev", category="网络工具", featured=0, accent="#FF6B6B",
        source_ref="clash-verge-rev/clash-verge-rev", publisher="Clash Verge Rev", license="GPL-3.0",
        homepage="https://github.com/clash-verge-rev/clash-verge-rev",
        icon_url="https://avatars.githubusercontent.com/clash-verge-rev",
        summary="基于 Tauri 的现代 Clash 桌面客户端",
        description="Clash Verge Rev 是 Clash Verge 的社区维护分支，使用 Tauri 构建，提供 deb 与 rpm 安装包。内置 Mihomo 核心，支持订阅导入、规则与全局模式切换、TUN 模式与 WebDAV 配置备份，界面清爽、资源占用低。",
    ),

    # ─────────────────────────────── Flathub ───────────────────────────────
    _fh(
        slug="firefox", name="Firefox", category="网络工具", featured=3, accent="#FF7139",
        source_ref="org.mozilla.firefox", publisher="Mozilla", license="MPL-2.0",
        homepage="https://www.mozilla.org/firefox/",
        summary="快速、私密、安全的开源浏览器",
        description="Firefox 是由 Mozilla 打造的开源浏览器，默认开启增强型跟踪保护，帮你减少跨站追踪。多账户容器、阅读模式与丰富扩展，让浏览更快也更安心。",
    ),
    _fh(
        slug="thunderbird", name="Thunderbird", category="办公效率", featured=0, accent="#1E78E8",
        source_ref="org.mozilla.Thunderbird", publisher="MZLA Technologies", license="MPL-2.0",
        homepage="https://www.thunderbird.net",
        summary="开源邮件、日历与新闻组客户端",
        description="Thunderbird 把多个邮箱账户、日历、联系人与聊天整合在一个窗口里。支持 OpenPGP 加密、快速筛选与标签管理，是注重隐私的桌面邮件首选。",
    ),
    _fh(
        slug="vlc", name="VLC", category="影音娱乐", featured=0, accent="#FF7A00",
        source_ref="org.videolan.VLC", publisher="VideoLAN", license="GPL-2.0",
        homepage="https://www.videolan.org/vlc/",
        summary="几乎什么格式都能播的全能播放器",
        description="VLC 内置大量解码器，无需额外安装即可播放 MP4、MKV、FLV 乃至网络流媒体。支持字幕同步、音视频滤镜、投屏与录制，跨平台且完全免费。",
    ),
    _fh(
        slug="gimp", name="GIMP", category="图形图像", featured=0, accent="#7A5B43",
        source_ref="org.gimp.GIMP", publisher="GIMP Team", license="GPL-3.0",
        homepage="https://www.gimp.org",
        summary="专业级开源图像编辑与合成工具",
        description="GIMP 提供图层、蒙版、通道、曲线与脚本自动化等完整图像处理能力。无论是修图、海报合成还是图标制作，都能通过插件和批处理扩展工作流。",
    ),
    _fh(
        slug="inkscape", name="Inkscape", category="图形图像", featured=0, accent="#2B2B2B",
        source_ref="org.inkscape.Inkscape", publisher="Inkscape Project", license="GPL-3.0",
        homepage="https://inkscape.org",
        summary="面向设计师的矢量绘图与排版工具",
        description="Inkscape 使用 SVG 作为原生格式，提供贝塞尔曲线、布尔运算、渐变与精确排版工具。适合制作图标、插画、示意图和可印刷的矢量作品。",
    ),
    _fh(
        slug="krita", name="Krita", category="图形图像", featured=0, accent="#7B61FF",
        source_ref="org.kde.krita", publisher="KDE", license="GPL-3.0",
        homepage="https://krita.org",
        summary="为画师打造的数字绘画工作室",
        description="Krita 拥有超过 100 种笔刷引擎、稳定器与动画时间轴，专为插画和概念设计优化。支持 PSD 分层导入与数位板压感，让创作过程自然流畅。",
    ),
    _fh(
        slug="blender", name="Blender", category="图形图像", featured=4, accent="#F5792A",
        source_ref="org.blender.Blender", publisher="Blender Foundation", license="GPL-3.0",
        homepage="https://www.blender.org",
        summary="从建模到渲染的全流程 3D 创作套件",
        description="Blender 集建模、雕刻、材质、骨骼动画、模拟、渲染与视频剪辑于一体。强大的 Cycles 与 EEVEE 渲染器、几何节点和庞大社区，让创意不受工具限制。",
    ),
    _fh(
        slug="libreoffice", name="LibreOffice", category="办公效率", featured=0, accent="#2E9B4F",
        source_ref="org.libreoffice.LibreOffice", publisher="The Document Foundation", license="MPL-2.0",
        homepage="https://www.libreoffice.org",
        summary="兼容 Office 格式的开源办公套件",
        description="LibreOffice 包含 Writer、Calc、Impress、Draw、Math 与 Base，覆盖文档、表格、演示与数据库。对 DOCX、XLSX、PPTX 兼容良好，是桌面办公的可靠开源选择。",
    ),
    _fh(
        slug="onlyoffice", name="ONLYOFFICE", category="办公效率", featured=0, accent="#FF6F3D",
        source_ref="org.onlyoffice.desktopeditors", publisher="ONLYOFFICE", license="AGPL-3.0",
        homepage="https://www.onlyoffice.com",
        summary="专注文档、表格与演示的桌面编辑器",
        description="ONLYOFFICE 桌面编辑器对 Microsoft Office 格式有出色的保真度，界面延续熟悉的选项卡布局。可离线编辑本地文件，也能连接 Nextcloud 等协作平台。",
    ),
    _fh(
        slug="obs", name="OBS Studio", category="影音娱乐", featured=5, accent="#2E2E38",
        source_ref="com.obsproject.Studio", publisher="OBS Project", license="GPL-2.0",
        homepage="https://obsproject.com",
        summary="专业级的直播推流与屏幕录制",
        description="OBS Studio 支持多场景切换、窗口与游戏采集、音频混音和滤镜，可推流到几乎所有主流平台。免费开源、插件生态成熟，是直播与录屏的行业标准工具。",
    ),
    _fh(
        slug="kdenlive", name="Kdenlive", category="影音娱乐", featured=0, accent="#3DAEE9",
        source_ref="org.kde.kdenlive", publisher="KDE", license="GPL-2.0",
        homepage="https://kdenlive.org",
        summary="功能全面的非线性视频剪辑软件",
        description="Kdenlive 支持多轨道剪辑、关键帧、转场、代理剪辑与丰富的音视频效果。界面直观、性能稳定，可胜任从短片到长片的完整后期流程。",
    ),
    _fh(
        slug="spotify", name="Spotify", category="影音娱乐", featured=0, accent="#1DB954",
        source_ref="com.spotify.Client", publisher="Spotify", license="专有软件（免费增值）",
        homepage="https://www.spotify.com",
        summary="随时随地聆听音乐与播客",
        description="Spotify 桌面客户端提供海量曲库、个性化歌单与播客内容，支持跨设备播放控制。免费账户即可在线收听，适合作为日常音乐与音频内容入口。",
    ),
    _fh(
        slug="discord", name="Discord", category="社交通讯", featured=0, accent="#5865F2",
        source_ref="com.discordapp.Discord", publisher="Discord", license="专有软件（免费增值）",
        homepage="https://discord.com",
        summary="为社群而生的语音、视频与文字聊天",
        description="Discord 以服务器和频道组织对话，支持低延迟语音、视频、屏幕共享与丰富机器人。无论是游戏开黑还是开源社区交流，都能快速建立自己的空间。",
    ),
    _fh(
        slug="telegram", name="Telegram", category="社交通讯", featured=0, accent="#2AABEE",
        source_ref="org.telegram.desktop", publisher="Telegram", license="GPL-3.0",
        homepage="https://telegram.org",
        summary="快速、安全且多端同步的即时通讯",
        description="Telegram 桌面版支持云端消息同步、超大群组、频道、文件传输与端到端加密的私密聊天。客户端开源、体积轻巧，消息在多设备之间无缝衔接。",
    ),
    _fh(
        slug="slack", name="Slack", category="社交通讯", featured=0, accent="#4A154B",
        source_ref="com.slack.Slack", publisher="Salesforce", license="专有软件（免费增值）",
        homepage="https://slack.com",
        summary="团队频道协作与消息中心",
        description="Slack 把团队沟通按频道、私信与话题串组织起来，支持 Huddle 语音、屏幕共享和上千种应用集成。适合远程团队把讨论与工作流集中在一处。",
    ),
    _fh(
        slug="zoom", name="Zoom", category="社交通讯", featured=0, accent="#2D8CFF",
        source_ref="us.zoom.Zoom", publisher="Zoom", license="专有软件（免费增值）",
        homepage="https://zoom.us",
        summary="稳定的云端视频会议与在线协作",
        description="Zoom 桌面客户端提供高清视频会议、屏幕共享、虚拟背景与会议录制。加入会议一键即达，适合远程办公、在线教学与跨团队沟通。",
    ),
    _fh(
        slug="bitwarden", name="Bitwarden", category="安全隐私", featured=0, accent="#175DDC",
        source_ref="com.bitwarden.desktop", publisher="Bitwarden", license="GPL-3.0",
        homepage="https://bitwarden.com",
        summary="开源、跨平台的密码与密钥管理",
        description="Bitwarden 帮你为每个网站生成并保存高强度独立密码，支持通行密钥、TOTP 两步验证与密码健康检查。端到端加密且代码开源，也可选择自托管服务。",
    ),
    _fh(
        slug="qbittorrent", name="qBittorrent", category="网络工具", featured=0, accent="#2F67B2",
        source_ref="org.qbittorrent.qBittorrent", publisher="qBittorrent Project", license="GPL-2.0",
        homepage="https://www.qbittorrent.org",
        summary="干净无广告的开源 BT 下载客户端",
        description="qBittorrent 提供磁力链接、种子搜索、RSS 订阅、限速与做种管理，界面类似经典下载工具却没有任何广告。基于 libtorrent，稳定且资源占用低。",
    ),
    _fh(
        slug="lutris", name="Lutris", category="游戏娱乐", featured=0, accent="#F2A100",
        source_ref="net.lutris.Lutris", publisher="Lutris", license="GPL-3.0",
        homepage="https://lutris.net",
        summary="集中管理 Linux 上的各类游戏",
        description="Lutris 把原生游戏、Wine、Steam 与模拟器统一到一个游戏库中，一键安装脚本自动处理运行环境。让你少折腾配置，把时间花在游戏本身。",
    ),
    _fh(
        slug="heroic", name="Heroic Games Launcher", category="游戏娱乐", featured=0, accent="#7A5AF8",
        source_ref="com.heroicgameslauncher.hgl", publisher="Heroic Games Launcher", license="GPL-3.0",
        homepage="https://heroicgameslauncher.com",
        summary="畅玩 Epic、GOG 与 Amazon 游戏",
        description="Heroic 是面向 Linux 的开源游戏启动器，可登录 Epic、GOG 与 Amazon 账户并管理游戏库。内置 Proton、Wine-GE 与云存档支持，安装与启动都很省心。",
    ),
    _fh(
        slug="steam", name="Steam", category="游戏娱乐", featured=0, accent="#1B2838",
        source_ref="com.valvesoftware.Steam", publisher="Valve", license="专有软件（免费使用）",
        homepage="https://store.steampowered.com",
        summary="全球最大的 PC 游戏平台",
        description="Steam 桌面客户端集游戏商店、库管理、创意工坊与好友社交于一体。借助 Proton 兼容层，越来越多 Windows 游戏可以直接在 Linux 上流畅运行。",
    ),
    _fh(
        slug="bottles", name="Bottles", category="实用工具", featured=0, accent="#E8A33D",
        source_ref="com.usebottles.bottles", publisher="Bottles", license="GPL-3.0",
        homepage="https://usebottles.com",
        summary="用容器方式运行 Windows 软件",
        description="Bottles 把 Wine 前缀包装成易于管理的“瓶子”，内置运行环境下载、依赖安装与备份功能。想尝试 Windows 应用或游戏时，比手动配置 Wine 轻松得多。",
    ),
    _fh(
        slug="mission-center", name="Mission Center", category="系统工具", featured=0, accent="#4F7CFF",
        source_ref="io.missioncenter.MissionCenter", publisher="Mission Center", license="GPL-3.0",
        homepage="https://missioncenter.io",
        summary="清爽直观的 CPU、内存与磁盘监控",
        description="Mission Center 以实时曲线和应用级列表展示 CPU、内存、磁盘、网络与 GPU 使用情况。界面现代、信息密度适中，可随时结束失控进程，是系统监视器的理想替代。",
    ),
    _fh(
        slug="flatseal", name="Flatseal", category="系统工具", featured=0, accent="#3B6FF5",
        source_ref="com.github.tchx84.Flatseal", publisher="Martin Abente Lahaye", license="GPL-3.0",
        homepage="https://github.com/tchx84/Flatseal",
        summary="可视化管理 Flatpak 应用权限",
        description="Flatseal 让你直观查看并修改每个 Flatpak 应用的文件系统、网络、设备与环境变量权限。无需记住命令行参数，就能收紧沙盒权限或在需要时放开访问。",
    ),
    _fh(
        slug="gearlever", name="Gear Lever", category="系统工具", featured=0, accent="#F26B3A",
        source_ref="it.mijorus.gearlever", publisher="Mijorus", license="GPL-3.0",
        homepage="https://github.com/mijorus/gearlever",
        summary="把 AppImage 集成进应用菜单并管理更新",
        description="Gear Lever 为散落的 AppImage 文件提供统一管理：移动到规范目录、生成桌面入口与图标、检查并应用新版本更新。让 AppImage 用起来像系统原生应用。",
    ),
    _fh(
        slug="warehouse", name="Warehouse", category="系统工具", featured=0, accent="#3A7BD5",
        source_ref="io.github.flattool.Warehouse", publisher="Flattool", license="GPL-3.0",
        homepage="https://github.com/flattool/warehouse",
        summary="管理 Flatpak 应用、仓库与残留数据",
        description="Warehouse 可以查看 Flatpak 应用详情、固定或回退版本、管理远程仓库，并清理卸载后残留的用户数据。对经常使用 Flatpak 的用户来说，是轻量而顺手的控制台。",
    ),

    # ─────────────────────────── 中文应用（Flathub） ───────────────────────────
    _fh(
        slug="wechat", name="微信", category="社交通讯", featured=0, accent="#07C160",
        source_ref="com.tencent.WeChat", publisher="腾讯", license="专有软件（免费使用）",
        homepage="https://weixin.qq.com",
        summary="Linux 原生微信，聊天、文件与小程序都在桌面端",
        description="微信 Linux 版由腾讯官方推出，支持单聊群聊、文件收发、图片视频、小程序与公众号阅读。界面与手机端一致，在 Linux 桌面上也能保持顺畅沟通。",
    ),
    _fh(
        slug="qq", name="QQ", category="社交通讯", featured=0, accent="#12B7F5",
        source_ref="com.qq.QQ", publisher="腾讯", license="专有软件（免费使用）",
        homepage="https://im.qq.com",
        summary="Linux 原生 QQ，聊天、频道与文件传输",
        description="腾讯 QQ Linux 版基于 NT 架构打造，支持消息同步、群聊、频道、文件传输、截图与深色模式。登录与聊天记录与 Windows / macOS 端无缝衔接。",
    ),
    _fh(
        slug="dingtalk", name="钉钉", category="社交通讯", featured=0, accent="#1677FF",
        source_ref="com.dingtalk.DingTalk", publisher="阿里巴巴", license="专有软件（免费使用）",
        homepage="https://www.dingtalk.com",
        summary="企业协同与办公沟通平台",
        description="钉钉把即时通讯、音视频会议、日程、待办、文档与审批整合在同一个客户端里，支持组织通讯录与消息已读回执。适合企业办公与远程协作。",
    ),
    _fh(
        slug="wps-office", name="WPS Office", category="办公效率", featured=0, accent="#E64340",
        source_ref="com.wps.Office", publisher="金山办公", license="专有软件（免费增值）",
        homepage="https://www.wps.cn",
        summary="兼容微软格式的国产办公套件",
        description="WPS Office 提供文字、表格、演示与 PDF 处理能力，深度兼容 docx、xlsx、pptx 格式。界面贴近中文办公习惯，支持云文档协作与丰富的模板资源。",
    ),
    _fh(
        slug="wemeet", name="腾讯会议", category="办公效率", featured=0, accent="#006EFF",
        source_ref="com.tencent.wemeet", publisher="腾讯", license="专有软件（免费增值）",
        homepage="https://meeting.tencent.com",
        summary="腾讯会议 Linux 客户端",
        description="腾讯会议 Linux 版提供高清视频会议、屏幕共享、会议录制与虚拟背景，支持一键入会与日历日程。远程办公与在线教学都能稳定使用。",
    ),
    _fh(
        slug="baidu-netdisk", name="百度网盘", category="网络工具", featured=0, accent="#2932E1",
        source_ref="com.baidu.NetDisk", publisher="百度", license="专有软件（免费使用）",
        homepage="https://pan.baidu.com",
        summary="百度网盘的 Linux 桌面客户端",
        description="百度网盘 Linux 版支持文件上传下载、断点续传、文件夹同步与在线预览，可直接访问云端文件，并与手机、网页端保持同步。",
    ),
    _fh(
        slug="netease-cloud-music", name="网易云音乐", category="影音娱乐", featured=0, accent="#C20C0C",
        source_ref="com.netease.CloudMusic", publisher="网易", license="专有软件（免费增值）",
        homepage="https://music.163.com",
        summary="网易云音乐 Linux 桌面版",
        description="网易云音乐 Linux 客户端支持在线播放、歌单管理、每日推荐与桌面歌词，延续经典的深色红色主题，在 Linux 上也能享受熟悉的音乐体验。",
    ),
    _fh(
        slug="xunlei", name="迅雷", category="网络工具", featured=0, accent="#1E90FF",
        source_ref="com.xunlei.Thunder", publisher="迅雷", license="专有软件（免费增值）",
        homepage="https://www.xunlei.com",
        summary="支持高速下载与云盘的下载工具",
        description="迅雷 Linux 版提供多线程加速下载、BT / 磁力链与云盘文件下载，支持断点续传与批量任务管理，是 Linux 桌面上的下载利器。",
    ),

    # ─────────────────────────── 官方渠道（厂商接口） ───────────────────────────
    _vd(
        slug="cursor", name="Cursor", category="开发工具", featured=0, accent="#111111",
        source_ref="cursor", publisher="Anysphere", license="专有软件（免费增值）",
        homepage="https://www.cursor.com", icon_url=SIMPLE_ICONS.format(slug="cursor", color="000000"),
        summary="内置 AI 助手的现代代码编辑器",
        description="Cursor 基于 VS Code 打造，把 AI 补全、对话式改代码、多文件重构与 Agent 模式融入日常开发。支持扩展生态、远程开发与团队协作，是当下流行的 AI 原生 IDE。",
    ),
    _vd(
        slug="workbuddy", name="WorkBuddy", category="AI 工具", featured=0, accent="#0052D9",
        source_ref="workbuddy", publisher="腾讯", license="专有软件（免费增值）",
        homepage="https://www.codebuddy.cn/",
        icon_url="https://download.codebuddy.cn/web/website/9ee213f674223c30040a970d9a17b84d88fb20df/assets/logo.svg",
        summary="腾讯出品的桌面 AI 智能体与办公助手",
        description="WorkBuddy 是腾讯推出的桌面 AI 智能体：用自然语言对话即可完成任务，能读写本地文件、运行代码、调用专家与技能，并内置自动化与资料库。Linux 版提供 deb 与 rpm 安装包。",
    ),
]

CATALOG_BY_SLUG: dict[str, dict[str, Any]] = {item["slug"]: item for item in CATALOG}

SOURCES: dict[str, dict[str, str]] = {
    GITHUB: {"id": GITHUB, "name": "GitHub Releases", "label": "GitHub Releases", "color": "#1B1F1A"},
    FLATHUB: {"id": FLATHUB, "name": "Flathub", "label": "Flathub", "color": "#2C6BF2"},
    VENDOR: {"id": VENDOR, "name": "官方渠道", "label": "官方渠道", "color": "#0F766E"},
    DIRECT: {"id": DIRECT, "name": "直链导入", "label": "直链导入", "color": "#B45309"},
}
