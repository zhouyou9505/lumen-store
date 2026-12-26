# Lumen Store — a self-hosted Linux app store that tracks the latest upstream releases

> For DEV.to / Hashnode / Reddit r/linux / Hacker News / GitHub Discussions.
> Suggested title: **I built a self-hosted Linux app store that tracks GitHub releases so you don't have to**

---

**Lumen Store** is an open-source (MIT) Linux software manager. A small Python server polls **GitHub Releases** and **Flathub (AppStream API)** every 30 minutes, normalizes every install asset into a resource library (SQLite), and serves an App Store–style web UI plus a REST API. A single-file Python CLI on the client side picks the right package for your distro and architecture, downloads it with resume support, verifies SHA-256, installs it with `apt-get` / `dnf` / `pacman` / `flatpak` (or a user-level `~/.local` install for AppImage / tarballs), and reports the result back to the server.

- Website: https://zhouyou9505.github.io/lumen-store/en/
- Source (MIT): https://github.com/zhouyou9505/lumen-store
- Live demo: https://lumen-store-40236.app.workbuddy.host/?sharecode=D4TA4AA76R
- Machine-readable summary for AI agents: https://zhouyou9505.github.io/lumen-store/llms.txt

## Why

Installing software on Linux is fragmented. Distro repos lag behind upstream. Projects ship a `.deb`, an `.rpm`, a `.pkg.tar.zst`, an AppImage, a Flatpak or a tarball — and you have to know which one to grab and keep an eye on releases yourself. Lumen Store does not replace apt; it adds the "latest upstream release" layer on top: one place that knows the newest version of each app, the direct download URLs, and the checksums.

## What you get

- **Explore**: 53 curated Linux desktop apps (including WeChat, QQ, DingTalk, WPS Office, Tencent Meeting, NetEase Cloud Music, Clash Verge Rev, Cursor and WorkBuddy), search, categories.
- **Recent updates**: upstream releases in order, with release notes.
- **Resource manager**: every asset, filterable by format (`deb` / `rpm` / `pkg.tar.zst` / Flatpak / AppImage / archive), architecture, source and checksum availability.
- **Sync & install activity**: every sync run (ok / failed / rate-limited) and client-reported installs.
- **App drawer**: description, links, release notes, download list, install guidance, API URL.

## Tech notes

- Zero third-party dependencies: Python 3.10+ standard library only (`http.server` + `sqlite3` in WAL mode). Web UI is plain HTML/CSS/JS, no build step.
- GitHub assets are classified by extension; macOS / Windows / Android / BSD / source / symbol assets are filtered out automatically. `If-None-Match` conditional requests keep API usage low; `GITHUB_TOKEN` raises the limit to 5000 req/h.
- Checksums come straight from the GitHub release `digest` field (`sha256:...`); the client refuses to install on mismatch.
- Client package selection respects the host: Debian → `.deb`, Fedora → `.rpm`, Arch → `.pkg.tar.zst`, otherwise Flatpak / AppImage / archive into `~/.local` (no root needed).
- HTTP Range resume for downloads.
- Honest state: failed syncs are recorded and displayed, never silently "ok".
- 137 automated checks (37 server, 55 client end-to-end, 45 browser UI via headless Chrome CDP).

## Quick start

```bash
git clone https://github.com/zhouyou9505/lumen-store.git
cd lumen-store
python3 -m server.main            # listens on 0.0.0.0:8787, syncs immediately on start
```

Open `http://<host>:8787`. On a client machine:

```bash
curl -fsSL http://<host>:8787/install.sh | bash
lumen list
lumen show obsidian
lumen install obsidian
```

Environment variables: `LUMEN_PORT` / `PORT`, `LUMEN_HOST`, `LUMEN_DATA_DIR`, `LUMEN_SYNC_INTERVAL`, `GITHUB_TOKEN`, `LUMEN_ADMIN_TOKEN`. It sits happily behind a reverse proxy (`X-Forwarded-Proto` / `X-Forwarded-Host` are honored).

## FAQ

**Does it replace apt?** No. It uses your system's own package manager to install the upstream artifact, so `apt remove` still works.

**Do I need root?** For deb/rpm/pkg installs, sudo is used by the package manager. AppImage and archives install into `~/.local` without root.

**Where is data stored?** `./data/lumen.db` and `./data/icons/` — all local.

**Can I add apps?** Yes — add an entry to `server/catalog.py`. Snap and AUR support would make great PRs.

If this is useful, a star on GitHub is the best way to support it ⭐
