/* ════════════════════════════════════════════════════════════════════════
   Lumen Store · management UI
   Vanilla JS SPA — no build step, no external dependencies.
   ════════════════════════════════════════════════════════════════════════ */
(() => {
  'use strict';

  // ───────────────────────────── constants ─────────────────────────────
  const ROUTES = ['explore', 'updates', 'resources', 'activity'];
  const SOURCE_NAMES = { github: 'GitHub Releases', flathub: 'Flathub', vendor: '官方渠道', direct: '直链导入' };
  const SOURCE_SHORT = { github: 'GitHub', flathub: 'Flathub', vendor: '官方渠道', direct: '直链导入' };
  const KIND_LABELS = { deb: 'DEB', rpm: 'RPM', pkg: 'PKG', appimage: 'AppImage', flatpak: 'Flatpak', archive: '归档', other: '文件' };
  const KIND_LONG = {
    deb: 'Debian / Ubuntu 安装包', rpm: 'Fedora / RHEL 安装包', pkg: 'Arch Linux 安装包',
    appimage: '免安装可执行镜像', flatpak: 'Flathub 沙盒应用', archive: '压缩归档（自动解压安装）', other: '其他文件',
  };
  const ARCH_LABELS = { amd64: 'x86_64', arm64: 'ARM64', armhf: 'ARMhf', any: '通用' };
  const HERO_BG = ['#D9F36F', '#CFE5FF', '#FFD8C6', '#F8E28F'];
  const UPDATE_PAGE = 8;
  const RES_PAGE_SIZE = 12;
  const TRIGGER_LABELS = { startup: '启动时同步', schedule: '定时同步', manual: '手动同步', websearch: '全网搜索导入' };
  const WS_STATUS = {
    pending: { label: '排队中', tone: 'run' },
    searching: { label: '全网搜索中', tone: 'run' },
    exists: { label: '平台已收录', tone: 'ok' },
    imported: { label: '已收录进资源库', tone: 'ok' },
    candidates: { label: '待确认', tone: 'warn' },
    not_found: { label: '未找到', tone: 'muted' },
    failed: { label: '搜索失败', tone: 'err' },
    dismissed: { label: '已忽略', tone: 'muted' },
  };
  const SYNC_STATUS = {
    ok: { label: '成功', icon: 'check' },
    partial: { label: '部分成功', icon: 'alert' },
    error: { label: '失败', icon: 'alert' },
    running: { label: '进行中', icon: 'refresh' },
    aborted: { label: '已中止', icon: 'clock' },
  };
  const INSTALL_STATUS = {
    success: { label: '安装成功', short: '成功', icon: 'check' },
    failed: { label: '安装失败', short: '失败', icon: 'alert' },
    started: { label: '开始安装', short: '进行中', icon: 'refresh' },
  };

  // ───────────────────────────── state ─────────────────────────────
  const state = {
    route: null,
    online: false,
    status: null,
    clockOffset: 0,
    query: '',
    category: '全部',
    source: '全部',
    sort: 'featured',
    explore: null,
    exploreSeq: 0,
    exploreLoading: false,
    heroApps: null,
    heroIndex: 0,
    heroTimer: null,
    heroPaused: false,
    updates: { items: [], total: 0, week_count: 0, loaded: false, loadingMore: false },
    updatesSeq: 0,
    resources: {
      items: [], total: 0, stats: null, facets: null, loaded: false, seq: 0,
      filters: { q: '', source: '', kind: '', arch: '', sort: 'recent', page: 1 },
    },
    activity: null,
    activitySeq: 0,
    websearch: { seq: 0, id: 0, query: '', record: null, error: '', timer: null, renderedKey: '' },
    pwa: { prompt: null, installed: false },
    layer: null,
    syncingRequest: false,
    viewError: false,
  };

  // ───────────────────────────── tiny helpers ─────────────────────────────
  const byId = (id) => document.getElementById(id);
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (c) => ESC_MAP[c]);
  const icon = (name, cls = '') => `<svg class="ico ${cls}" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
  const pad2 = (n) => String(n).padStart(2, '0');
  const truncate = (text, max) => {
    const chars = Array.from(String(text || ''));
    return chars.length > max ? chars.slice(0, max).join('') + '…' : chars.join('');
  };

  // ───────────────────────────── formatting ─────────────────────────────
  function nowMs() { return Date.now() + (state.clockOffset || 0); }

  function formatBytes(bytes, zeroLabel = '—') {
    let n = Number(bytes) || 0;
    if (n <= 0) return zeroLabel;
    const units = ['B', 'KB', 'MB', 'GB', 'TB'];
    let i = 0;
    while (n >= 1024 && i < units.length - 1) { n /= 1024; i += 1; }
    const text = i === 0 ? String(Math.round(n)) : (n >= 100 ? String(Math.round(n)) : n.toFixed(1));
    return `${text} ${units[i]}`;
  }

  function formatVersion(v) { return v ? (v === 'latest' ? '直链' : `v${v}`) : ''; }

  function timeValue(iso) {
    if (!iso) return NaN;
    return new Date(iso).getTime();
  }

  function formatDate(iso) {
    const t = timeValue(iso);
    if (!Number.isFinite(t)) return '—';
    return new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'short', day: 'numeric' }).format(new Date(t));
  }

  function formatDateTime(iso) {
    const t = timeValue(iso);
    if (!Number.isFinite(t)) return '—';
    return new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(t));
  }

  function formatShortDateTime(iso) {
    const t = timeValue(iso);
    if (!Number.isFinite(t)) return '—';
    return new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }).format(new Date(t));
  }

  function relativeTime(iso) {
    const t = timeValue(iso);
    if (!Number.isFinite(t)) return '—';
    const diff = nowMs() - t;
    if (diff < 0) return futureTime(iso);
    const sec = Math.floor(diff / 1000);
    if (sec < 45) return '刚刚';
    const min = Math.floor(sec / 60);
    if (min < 60) return `${Math.max(1, min)} 分钟前`;
    const hr = Math.floor(min / 60);
    if (hr < 24) return `${hr} 小时前`;
    const day = Math.floor(hr / 24);
    if (day < 7) return `${day} 天前`;
    if (day < 30) return `${Math.floor(day / 7)} 周前`;
    if (day < 365) return `${Math.floor(day / 30)} 个月前`;
    return formatDate(iso);
  }

  function futureTime(iso) {
    const t = timeValue(iso);
    if (!Number.isFinite(t)) return '—';
    const diff = t - nowMs();
    if (diff <= 5000) return '即将开始';
    const sec = Math.ceil(diff / 1000);
    if (sec < 60) return `${sec} 秒后`;
    const min = Math.ceil(sec / 60);
    if (min < 60) return `${min} 分钟后`;
    const hr = Math.floor(min / 60);
    const rem = min % 60;
    if (hr < 24) return rem ? `${hr} 小时 ${rem} 分钟后` : `${hr} 小时后`;
    return `${Math.floor(hr / 24)} 天后`;
  }

  function kindBadge(kind) {
    const k = Object.prototype.hasOwnProperty.call(KIND_LABELS, kind) ? kind : 'other';
    return `<span class="kind-badge kind-${k}">${esc(KIND_LABELS[k])}</span>`;
  }

  function sourceTag(source, ghost = false) {
    const s = Object.prototype.hasOwnProperty.call(SOURCE_NAMES, source) ? source : 'github';
    return `<span class="source-tag ${s}${ghost ? ' ghost' : ''}">${esc(SOURCE_NAMES[s])}</span>`;
  }

  function formatsHtml(formats, max = 2) {
    const list = (formats || []).filter(Boolean);
    if (!list.length) return '';
    const shown = list.slice(0, max).map(kindBadge).join('');
    const more = list.length > max ? `<span class="card-more">+${list.length - max}</span>` : '';
    return shown + more;
  }

  function statusBadge(status, label) {
    const meta = SYNC_STATUS[status] || { label: label || status };
    return `<span class="status-badge ${esc(status)}">${esc(label || meta.label)}</span>`;
  }

  // ───────────────────────────── API ─────────────────────────────
  async function api(path, options = {}) {
    const init = { method: options.method || 'GET', headers: { Accept: 'application/json' } };
    if (options.body !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(options.body);
    }
    let res;
    try {
      res = await fetch(path, init);
    } catch (networkError) {
      const err = new Error('无法连接到 Lumen 服务，请确认服务端正在运行。');
      err.network = true;
      throw err;
    }
    let data = null;
    try { data = await res.json(); } catch (parseError) { data = null; }
    if (!res.ok) {
      const message = data && data.error && data.error.message ? data.error.message : `请求失败（HTTP ${res.status}）`;
      const err = new Error(message);
      err.status = res.status;
      err.code = data && data.error ? data.error.code : '';
      throw err;
    }
    return data;
  }

  async function copyText(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(text);
        return true;
      }
    } catch (clipboardError) { /* fall through to legacy path */ }
    try {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.left = '-9999px';
      ta.style.top = '0';
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, ta.value.length);
      const ok = document.execCommand('copy');
      ta.remove();
      return ok;
    } catch (fallbackError) {
      return false;
    }
  }

  // ───────────────────────────── toast ─────────────────────────────
  function showToast(message, tone = 'ok') {
    const root = byId('toast-root');
    if (!root) return;
    while (root.children.length >= 3) root.firstElementChild.remove();
    const toast = document.createElement('div');
    toast.className = `toast ${tone}`;
    const ico = tone === 'error' ? 'alert' : tone === 'info' ? 'info' : 'check';
    toast.innerHTML = `<span class="toast-ico">${icon(ico)}</span><span>${esc(message)}</span>`;
    root.appendChild(toast);
    window.setTimeout(() => {
      toast.classList.add('is-leaving');
      window.setTimeout(() => toast.remove(), 240);
    }, 3200);
  }

  // ───────────────────────────── chrome ─────────────────────────────
  function setBadge(id, count) {
    const el = byId(id);
    if (!el) return;
    if (count && count > 0) {
      el.textContent = count > 999 ? '999+' : String(count);
      el.hidden = false;
    } else {
      el.hidden = true;
    }
  }

  function updateChrome() {
    const s = state.status;
    const route = state.route;
    $$('.nav-item').forEach((a) => {
      const active = a.dataset.nav === route;
      a.classList.toggle('active', active);
      if (active) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
    });
    $$('.source-link').forEach((btn) => {
      btn.classList.toggle('active', route === 'explore' && state.source === btn.dataset.source);
    });

    const online = state.online && !!s;
    const sync = s ? s.sync : null;
    const running = !!(sync && sync.running);
    const lastSync = s ? s.last_sync : null;

    // Server card
    const card = byId('server-card');
    if (card) card.classList.toggle('is-offline', !online);
    const serverDot = byId('server-dot');
    if (serverDot) serverDot.classList.toggle('off', !online);
    const serverState = byId('server-state');
    if (serverState) serverState.textContent = online ? '服务在线' : '连接中断';
    const serverUrl = byId('server-url');
    if (serverUrl) serverUrl.textContent = location.host || '127.0.0.1:8787';

    if (!online) {
      setBadge('nav-resources-count', 0);
      setBadge('nav-updates-count', 0);
      const dot = byId('freshness-dot');
      if (dot) { dot.classList.remove('warn'); dot.classList.add('off'); }
      const ft = byId('freshness-text');
      if (ft) ft.textContent = state.status ? '服务连接中断' : '连接中…';
      const freshness = byId('freshness');
      if (freshness) freshness.classList.remove('is-syncing');
      const syncBtn = byId('sync-btn');
      if (syncBtn) { syncBtn.classList.remove('is-loading'); syncBtn.disabled = false; }
      const syncText = byId('sync-btn-text');
      if (syncText) syncText.textContent = '立即同步';
      const side = byId('side-sync-text');
      if (side) side.textContent = state.status ? '服务连接中断' : '正在连接服务…';
      const sideDot = byId('side-source-dot');
      if (sideDot) { sideDot.classList.remove('warn'); sideDot.classList.add('off'); }
      return;
    }

    const c = s.counts;
    setBadge('nav-resources-count', c.resources);
    setBadge('nav-updates-count', c.recent_updates);
    $$('[data-src-count]').forEach((el) => {
      const item = (s.sources || []).find((x) => x.id === el.dataset.srcCount);
      el.textContent = item ? String(item.apps) : '—';
    });

    // Freshness pill
    const dot = byId('freshness-dot');
    const ft = byId('freshness-text');
    const freshness = byId('freshness');
    if (dot) dot.classList.remove('off');
    if (freshness) freshness.classList.toggle('is-syncing', running);
    if (running) {
      if (dot) dot.classList.add('warn');
      const p = sync.progress || { done: 0, total: 0 };
      if (ft) ft.textContent = p.total ? `同步中 ${p.done}/${p.total}` : '正在同步…';
      if (freshness) freshness.title = '正在从官方发布源同步最新版本';
    } else {
      if (dot) { dot.classList.remove('warn'); dot.classList.remove('off'); }
      if (ft) ft.textContent = lastSync && lastSync.finished_at ? `更新于 ${relativeTime(lastSync.finished_at)}` : '等待首次同步';
      if (freshness) freshness.title = lastSync && lastSync.finished_at ? `最近同步：${formatDateTime(lastSync.finished_at)}` : '尚未完成任何同步';
    }

    // Sync button
    const syncBtn = byId('sync-btn');
    const syncText = byId('sync-btn-text');
    if (syncBtn) {
      syncBtn.classList.toggle('is-loading', running);
      syncBtn.disabled = running;
      syncBtn.setAttribute('aria-busy', running ? 'true' : 'false');
    }
    if (syncText) syncText.textContent = running ? '同步中' : '立即同步';

    // Sidebar live line
    const side = byId('side-sync-text');
    const sideDot = byId('side-source-dot');
    if (sideDot) { sideDot.classList.remove('off'); sideDot.classList.toggle('warn', running); }
    if (side) {
      if (running) {
        const p = sync.progress || { done: 0, total: 0 };
        side.textContent = p.total ? `正在同步 ${p.done}/${p.total}` : '正在同步…';
      } else {
        side.textContent = lastSync && lastSync.finished_at ? `实时同步中 · ${relativeTime(lastSync.finished_at)}` : '等待首次同步';
      }
    }

    // Intro metrics (if explore is rendered)
    $$('[data-metric]').forEach((el) => {
      if (el.dataset.metric === 'apps') el.textContent = String(c.apps);
      else if (el.dataset.metric === 'resources') el.textContent = String(c.resources);
      else if (el.dataset.metric === 'ratio') el.innerHTML = `${Math.round((c.verification_ratio || 0) * 100)}<span class="unit">%</span>`;
    });

    // First-sync progress bars
    if (running) {
      const p = sync.progress || { done: 0, total: 0 };
      const pct = p.total ? Math.max(2, Math.round((p.done / p.total) * 100)) : 4;
      $$('[data-sync-progress]').forEach((el) => { el.style.width = `${pct}%`; });
      $$('[data-sync-count]').forEach((el) => { el.textContent = `${p.done} / ${p.total || '…'}`; });
    }
  }

  async function refreshStatus() {
    let s;
    try {
      s = await api('/api/status');
    } catch (err) {
      if (state.online) {
        state.online = false;
        updateChrome();
      }
      return;
    }
    const prev = state.status;
    const prevLastId = prev && prev.last_sync ? prev.last_sync.id : 0;
    const wasRunning = !!(prev && prev.sync && prev.sync.running);
    const cameOnline = !state.online && !!prev;
    state.status = s;
    state.online = true;
    state.clockOffset = new Date(s.server_time).getTime() - Date.now();
    updateChrome();

    const finished = !s.sync.running && s.last_sync && (s.last_sync.id !== prevLastId || wasRunning);
    if (prev && finished) {
      announceSync(s.last_sync);
      if (s.last_sync.status === 'error' && state.route === 'explore' && !state.explore && !state.viewError) {
        // keep current view; user can retry
      }
      reloadCurrentView();
    } else if (prev && cameOnline && state.viewError) {
      loadRoute({ skeleton: true });
    }
  }

  function announceSync(last) {
    if (!last) return;
    if (last.status === 'running') return;
    if (last.status === 'ok') {
      if (last.new_apps > 0 && last.new_releases > 0) showToast(`同步完成 · 新收录 ${last.new_apps} 个应用，更新 ${last.new_releases} 个版本`, 'ok');
      else if (last.new_apps > 0) showToast(`同步完成 · 新收录 ${last.new_apps} 个应用，共 ${last.resources_total} 个资源`, 'ok');
      else if (last.new_releases > 0) showToast(`同步完成 · 发现 ${last.new_releases} 个新版本`, 'ok');
      else showToast(`同步完成 · 全部 ${last.apps_ok} 个应用已是最新`, 'ok');
    } else if (last.status === 'partial') {
      showToast(`同步完成，${last.apps_failed} 个应用未能更新`, 'info');
    } else if (last.status === 'error') {
      showToast('同步失败，请检查网络或 GitHub API 配额后重试', 'error');
    } else if (last.status === 'aborted') {
      showToast('上一次同步被中断，已重新安排', 'info');
    }
  }

  async function triggerSync() {
    if (state.syncingRequest) return;
    state.syncingRequest = true;
    try {
      const res = await api('/api/sync', { method: 'POST', body: { trigger: 'manual' } });
      showToast(res.message || '同步任务已启动', 'info');
    } catch (err) {
      if (err.status === 401) showToast('需要管理令牌：请配置 LUMEN_ADMIN_TOKEN 后通过 API 触发', 'error');
      else showToast(err.message || '触发同步失败', 'error');
    } finally {
      state.syncingRequest = false;
    }
    await refreshStatus();
  }

  // ───────────────────────────── routing ─────────────────────────────
  function currentRoute() {
    const raw = (location.hash || '').replace(/^#\/?/, '').split('?')[0].replace(/\/+$/, '');
    return ROUTES.includes(raw) ? raw : 'explore';
  }

  async function handleRouteChange() {
    const route = currentRoute();
    const changed = route !== state.route;
    state.route = route;
    closeLayer({ restoreFocus: false, silent: true });
    stopHeroTimer();
    stopWebSearchPoll();
    updateChrome();
    await loadRoute({ skeleton: true });
    if (changed) window.scrollTo({ top: 0, behavior: 'auto' });
  }

  async function loadRoute({ skeleton = true } = {}) {
    if (state.route === 'explore') return loadExplore({ skeleton });
    if (state.route === 'updates') return loadUpdates({ skeleton });
    if (state.route === 'resources') return loadResources({ skeleton });
    if (state.route === 'activity') return loadActivity({ skeleton });
    return undefined;
  }

  async function reloadCurrentView() {
    if (state.route === 'explore') return loadExplore({ skeleton: false });
    if (state.route === 'updates') return loadUpdates({ skeleton: false });
    if (state.route === 'resources') return loadResources({ skeleton: false });
    if (state.route === 'activity') return loadActivity({ skeleton: false });
    return undefined;
  }

  function renderViewError(err, retryAction = 'retry-route') {
    state.viewError = true;
    const view = byId('view');
    if (!view) return;
    view.innerHTML = `
      <div class="error-banner" role="alert">${icon('alert')}<div><strong>无法获取数据</strong>${esc(err && err.message ? err.message : '请求失败')}</div></div>
      <div class="empty-state">
        <div class="empty-art">${icon('wifi-off')}</div>
        <h3>暂时连不上 Lumen 服务</h3>
        <p>请确认服务端仍在运行、网络与地址正确，然后再试一次。</p>
        <button class="btn btn-dark" type="button" data-action="${retryAction}">${icon('refresh')} 重新加载</button>
      </div>`;
  }

  // ───────────────────────────── explore ─────────────────────────────
  function ratioHtml(counts) {
    if (!counts) return '—';
    return `${Math.round((counts.verification_ratio || 0) * 100)}<span class="unit">%</span>`;
  }

  function introHtml() {
    const c = state.status ? state.status.counts : null;
    return `
      <section class="intro">
        <div class="intro-copy">
          <p class="eyebrow"><span class="eyebrow-line"></span>实时更新的 Linux 应用商店</p>
          <h1 class="intro-title">好软件，<span class="hl">永远最新。</span></h1>
          <p class="intro-sub">从 GitHub Releases、Flathub 与官方渠道实时抓取版本与官方下载链接，统一收进资源库，再交给客户端下载、校验并安装到本机。</p>
        </div>
        <div class="intro-metrics" aria-label="资源库概况">
          <div class="metric"><span class="metric-num" data-metric="apps">${c ? c.apps : '—'}</span><span class="metric-label">款精选应用</span></div>
          <div class="metric"><span class="metric-num" data-metric="resources">${c ? c.resources : '—'}</span><span class="metric-label">个最新下载资源</span></div>
          <div class="metric"><span class="metric-num" data-metric="ratio">${ratioHtml(c)}</span><span class="metric-label">资源校验覆盖</span></div>
        </div>
      </section>`;
  }

  function cardSkeletonHtml() {
    return `<div class="sk-card" aria-hidden="true">
      <div class="sk-row"><span class="skeleton sk-avatar"></span><div style="flex:1"><div class="skeleton sk-line w60" style="margin-bottom:9px"></div><div class="skeleton sk-line w40" style="height:10px"></div></div></div>
      <div class="skeleton sk-line w100"></div><div class="skeleton sk-line w80"></div>
      <div style="margin-top:auto;display:flex;gap:8px;padding-top:12px"><div class="skeleton sk-line" style="width:64px;height:22px"></div><div class="skeleton sk-line" style="width:84px;height:22px;margin-left:auto"></div></div>
    </div>`;
  }

  function catalogSkeletonHtml() {
    return `<section class="section" aria-hidden="true">
      <div class="section-head"><div><div class="skeleton sk-line" style="width:120px;height:10px;margin-bottom:10px"></div><div class="skeleton sk-line" style="width:170px;height:26px"></div></div></div>
      <div class="chips">${Array.from({ length: 7 }).map(() => '<span class="skeleton" style="width:86px;height:34px;border-radius:99px"></span>').join('')}</div>
      <div class="app-grid">${Array.from({ length: 6 }).map(cardSkeletonHtml).join('')}</div>
    </section>`;
  }

  function exploreSkeletonHtml() {
    return `${introHtml()}
      <div class="skeleton" style="height:322px;border-radius:28px" aria-hidden="true"></div>
      ${catalogSkeletonHtml()}`;
  }

  function bootstrapHtml() {
    const sync = state.status ? state.status.sync : null;
    const running = !!(sync && sync.running);
    const p = sync && sync.progress ? sync.progress : { done: 0, total: 0 };
    const pct = running && p.total ? Math.max(2, Math.round((p.done / p.total) * 100)) : 0;
    return `<section class="bootstrap" aria-live="polite">
      <div class="bootstrap-sun">${icon('refresh')}</div>
      <h2>${running ? '正在建立你的应用商店' : '资源库还没有数据'}</h2>
      <p>${running ? '正在从 GitHub Releases、Flathub 与官方渠道拉取最新版本、官方下载链接与校验摘要。首次同步通常需要半分钟，完成后会自动展示全部应用。' : '还没有完成过同步。点击右上角的「立即同步」，从官方发布源获取最新版本与下载链接。'}</p>
      <div class="bootstrap-progress"><div class="bootstrap-bar" data-sync-progress style="width:${pct}%"></div></div>
      <span class="bootstrap-count" data-sync-count>${running ? `${p.done} / ${p.total || '…'}` : '等待同步'}</span>
    </section>`;
  }

  function heroHtml(list) {
    const idx = ((state.heroIndex % list.length) + list.length) % list.length;
    const app = list[idx];
    const bg = HERO_BG[idx % HERO_BG.length];
    const num = pad2(idx + 1);
    const formats = (app.formats || []).slice(0, 3).map(kindBadge).join('');
    return `<section class="hero" id="hero" style="--hero-bg:${bg}" aria-label="编辑精选：${esc(app.name)}">
      <div class="hero-copy">
        <span class="hero-tag">编辑精选 · ${num} / ${pad2(list.length)}</span>
        <div class="hero-title-row"><h2 class="hero-title">${esc(app.name)}</h2>${app.version ? `<span class="hero-ver">${esc(formatVersion(app.version))}</span>` : ''}</div>
        <p class="hero-summary">${esc(app.summary)}</p>
        <p class="hero-desc">${esc(truncate(app.description || '', 96))}</p>
        <div class="hero-meta">
          <span>${esc(app.category)}</span><span class="sep"></span><span>${esc(SOURCE_NAMES[app.source] || app.source)}</span><span class="sep"></span><span>${app.resource_count || 0} 个下载资源</span>${formats ? `<span class="sep fmt-sep"></span><span class="hero-formats">${formats}</span>` : ''}
        </div>
        <div class="hero-actions">
          <button class="btn btn-dark btn-lg" type="button" data-action="install-guide" data-slug="${esc(app.slug)}">${icon('terminal')} 安装到本机</button>
          <button class="btn btn-outline btn-lg" type="button" data-action="open-app" data-slug="${esc(app.slug)}">查看详情 ${icon('arrow-right')}</button>
        </div>
      </div>
      <div class="hero-art">
        <span class="hero-art-index" aria-hidden="true">${num}</span>
        <span class="hero-blob" style="background:${esc(app.accent || '#ffffff')};opacity:.86" aria-hidden="true"></span>
        <span class="hero-ring" aria-hidden="true"></span><span class="hero-ring r2" aria-hidden="true"></span>
        <button class="hero-icon-card" type="button" data-action="open-app" data-slug="${esc(app.slug)}" aria-label="查看 ${esc(app.name)} 详情">
          <img src="${esc(app.icon)}" alt="${esc(app.name)} 图标" width="122" height="122">
        </button>
        <span class="hero-chip">最新版本 · ${esc(formatVersion(app.version) || '待同步')}</span>
        <span class="hero-chip chip-2">${app.resource_count || 0} 个官方资源</span>
      </div>
      <div class="hero-controls">
        <button class="hero-arrow" type="button" data-action="hero-prev" aria-label="上一个精选应用">${icon('chevron-left')}</button>
        <div class="hero-dots" role="tablist" aria-label="精选应用切换">
          ${list.map((a, i) => `<button class="hero-dot${i === idx ? ' active' : ''}" type="button" data-action="hero-to" data-index="${i}" aria-label="切换到 ${esc(a.name)}" aria-current="${i === idx ? 'true' : 'false'}"></button>`).join('')}
        </div>
        <button class="hero-arrow" type="button" data-action="hero-next" aria-label="下一个精选应用">${icon('chevron-right')}</button>
      </div>
    </section>`;
  }

  function heroList() {
    let list = state.heroApps || [];
    if (state.source !== '全部') {
      const filtered = list.filter((a) => a.source === state.source);
      if (filtered.length) list = filtered;
    }
    return list;
  }

  function renderHeroDom() {
    const hero = byId('hero');
    if (!hero) return;
    const list = heroList();
    if (!list.length) return;
    hero.outerHTML = heroHtml(list);
    attachHeroHover();
  }

  function attachHeroHover() {
    const hero = byId('hero');
    if (!hero) return;
    hero.onmouseenter = () => { state.heroPaused = true; };
    hero.onmouseleave = () => { state.heroPaused = false; };
    hero.onfocusin = () => { state.heroPaused = true; };
    hero.onfocusout = () => { state.heroPaused = false; };
  }

  function stopHeroTimer() {
    if (state.heroTimer) { window.clearInterval(state.heroTimer); state.heroTimer = null; }
    state.heroPaused = false;
  }

  function setupHeroTimer() {
    stopHeroTimer();
    if (state.route !== 'explore') return;
    const list = heroList();
    if (list.length < 2) return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    state.heroTimer = window.setInterval(() => {
      if (state.heroPaused || document.hidden || state.layer || state.route !== 'explore') return;
      const current = heroList();
      if (current.length < 2 || !byId('hero')) return;
      state.heroIndex = (state.heroIndex + 1) % current.length;
      renderHeroDom();
    }, 8000);
  }

  function rotateHero(delta, absoluteIndex = null) {
    const list = heroList();
    if (!list.length) return;
    if (absoluteIndex !== null) state.heroIndex = ((absoluteIndex % list.length) + list.length) % list.length;
    else state.heroIndex = ((state.heroIndex + delta) % list.length + list.length) % list.length;
    renderHeroDom();
    setupHeroTimer();
  }

  function appCardHtml(app) {
    const ready = !!app.version;
    const fail = app.sync_status === 'error' && !ready;
    const version = ready
      ? `<span class="version-pill" title="最新版本 ${esc(app.version)}">${esc(truncate(formatVersion(app.version), 16))}</span>`
      : `<span class="version-pill is-pending">${fail ? '同步失败' : '等待同步'}</span>`;
    const time = ready ? `<span class="foot-time">${esc(relativeTime(app.published_at))}</span>` : '';
    const formats = ready ? formatsHtml(app.formats, 2) : '';
    const summary = app.sync_status === 'error' && app.sync_error && !ready
      ? `同步遇到问题：${app.sync_error}`
      : app.summary;
    return `<article class="app-card${fail ? ' is-error' : ''}" role="button" tabindex="0" data-action="open-app" data-slug="${esc(app.slug)}" aria-label="查看 ${esc(app.name)} 详情">
      <div class="app-card-top">
        <span class="app-icon"><img src="${esc(app.icon)}" alt="" width="54" height="54" loading="lazy"></span>
        <div class="app-card-title"><h3>${esc(app.name)}</h3><p class="app-pub">${esc(app.publisher || '未知开发者')}</p></div>
        ${sourceTag(app.source, true)}
      </div>
      <p class="app-summary">${esc(summary)}</p>
      <div class="app-card-foot">
        ${version}${time}
        <span class="foot-formats">${formats}</span>
        <span class="card-arrow" aria-hidden="true">${icon('arrow-right')}</span>
      </div>
    </article>`;
  }

  function catalogHtml(data) {
    const items = data.items || [];
    const facets = data.facets || { categories: [], sources: [] };
    const hasFilter = !!(state.query.trim() || state.category !== '全部' || state.source !== '全部');
    const chips = [{ name: '全部', count: state.status ? state.status.counts.apps : data.total }]
      .concat(facets.categories || [])
      .map((c) => `<button class="chip${state.category === c.name ? ' active' : ''}" type="button" role="tab" aria-selected="${state.category === c.name}" data-action="set-category" data-category="${esc(c.name)}">${esc(c.name)}<span class="n">${c.count}</span></button>`).join('');

    const segs = [{ id: 'all', label: '全部' }, { id: 'github', label: 'GitHub' }, { id: 'flathub', label: 'Flathub' }, { id: 'vendor', label: '官方渠道' }, { id: 'direct', label: '直链导入' }]
      .map((s) => {
        const active = (s.id === 'all' && state.source === '全部') || state.source === s.id;
        const dotColor = s.id === 'flathub' ? 'var(--blue)' : (s.id === 'vendor' ? '#0F766E' : (s.id === 'direct' ? '#B45309' : 'var(--ink)'));
        return `<button type="button" class="${active ? 'active' : ''}" aria-pressed="${active}" data-action="set-source" data-source="${s.id}">${s.id !== 'all' ? `<span class="seg-dot" style="background:${dotColor}"></span>` : ''}${esc(s.label)}</button>`;
      }).join('');

    const sortOptions = [
      ['featured', '默认排序 · 精选优先'], ['updated', '最近发布'], ['popular', '下载热度'], ['name', '名称 A–Z'],
    ].map(([value, label]) => `<option value="${value}"${state.sort === value ? ' selected' : ''}>${label}</option>`).join('');

    const filterParts = [];
    if (state.query.trim()) filterParts.push(`关键词「${esc(state.query.trim())}」`);
    if (state.category !== '全部') filterParts.push(`分类「${esc(state.category)}」`);
    if (state.source !== '全部') filterParts.push(`来源「${esc(SOURCE_NAMES[state.source] || state.source)}」`);

    const grid = items.length
      ? `<div class="app-grid" id="app-grid">${items.map(appCardHtml).join('')}</div>`
      : `<div class="empty-state">
          <div class="empty-art">${icon('search')}</div>
          <h3>没有找到符合条件的应用</h3>
          <p>换一个关键词，或者清除筛选条件后再看看。</p>
          <button class="btn btn-dark" type="button" data-action="clear-filters">${icon('refresh')} 清除全部筛选</button>
        </div>`;

    return `<section class="section" id="catalog">
      <div class="section-head">
        <div>
          <p class="eyebrow"><span class="eyebrow-line"></span>Browse the catalogue</p>
          <h2 class="section-title">全部应用 <span class="count">${data.total}</span></h2>
        </div>
        <div class="section-tools">
          <div class="seg" role="group" aria-label="按软件源筛选">${segs}</div>
          <select class="control" id="explore-sort" aria-label="排序方式">${sortOptions}</select>
        </div>
      </div>
      <div class="chips" role="tablist" aria-label="按分类筛选">${chips}</div>
      ${hasFilter ? `<div class="result-line"><span>筛选：${filterParts.join(' · ')}，共 <b>${data.total}</b> 款应用</span><button class="link-btn" type="button" data-action="clear-filters">清除筛选</button></div>` : ''}
      ${grid}
    </section>`;
  }

  function renderExplore() {
    const view = byId('view');
    const data = state.explore;
    if (!view || !data) return;
    state.viewError = false;
    const s = state.status;
    const firstSync = !!(s && s.sync.running && s.counts.resources === 0);

    if (firstSync) {
      view.innerHTML = `${introHtml()}${bootstrapHtml()}${catalogSkeletonHtml()}`;
      updateChrome();
      return;
    }

    const list = heroList();
    view.innerHTML = `${introHtml()}${list.length ? heroHtml(list) : ''}${catalogHtml(data)}`;
    updateChrome();
    attachHeroHover();
    setupHeroTimer();
    if (!list.length) byId('catalog')?.scrollIntoView({ block: 'start', behavior: 'auto' });
  }

  async function loadExplore({ skeleton = false } = {}) {
    const seq = ++state.exploreSeq;
    state.exploreLoading = true;
    if (skeleton) {
      state.viewError = false;
      byId('view').innerHTML = exploreSkeletonHtml();
      updateChrome();
    }
    const params = new URLSearchParams({ limit: '100', sort: state.sort });
    const q = state.query.trim();
    if (q) params.set('q', q);
    if (state.category !== '全部') params.set('category', state.category);
    if (state.source !== '全部') params.set('source', state.source);
    let data;
    try {
      data = await api(`/api/apps?${params.toString()}`);
    } catch (err) {
      if (seq === state.exploreSeq && state.route === 'explore') {
        state.exploreLoading = false;
        renderViewError(err);
      }
      return;
    }
    if (seq !== state.exploreSeq || state.route !== 'explore') return;
    state.exploreLoading = false;
    state.explore = data;
    const noFilter = !q && state.category === '全部' && state.source === '全部';
    if (noFilter || !state.heroApps || !state.heroApps.length) {
      const featured = data.items.filter((a) => a.featured > 0).sort((a, b) => a.featured - b.featured);
      const source = featured.length ? featured : data.items.slice(0, 4);
      state.heroApps = source.slice(0, 4);
      if (state.heroIndex >= state.heroApps.length) state.heroIndex = 0;
    }
    renderExplore();
  }

  function clearExploreFilters() {
    state.query = '';
    state.category = '全部';
    state.source = '全部';
    state.sort = 'featured';
    const search = byId('global-search');
    if (search) search.value = '';
    updateChrome();
    loadExplore({ skeleton: false });
  }

  // ───────────────────────────── updates ─────────────────────────────
  function updatesHeadHtml(weekCount) {
    return `<header class="page-head">
      <div>
        <p class="eyebrow"><span class="eyebrow-line"></span>Release radar</p>
        <h1 class="page-title">最近更新</h1>
        <p class="page-lede">来自官方发布源的新版本，按发布时间从新到旧排列。${weekCount !== null && weekCount !== undefined ? `过去 7 天共有 <b>${weekCount}</b> 个应用发布了新版本。` : '正在读取最新发布动态…'}</p>
      </div>
    </header>`;
  }

  function updateRowSkeletonHtml() {
    return `<div class="sk-card" style="min-height:84px;flex-direction:row;align-items:center;gap:14px;padding:18px 20px" aria-hidden="true">
      <span class="skeleton" style="width:46px;height:46px;border-radius:13px;flex:none"></span>
      <div style="flex:1"><div class="skeleton sk-line w40" style="margin-bottom:8px"></div><div class="skeleton sk-line w80" style="height:10px"></div></div>
      <span class="skeleton sk-line" style="width:64px;height:26px"></span>
    </div>`;
  }

  function updatesSkeletonHtml() {
    return `${updatesHeadHtml(null)}
      <div class="updates-layout">
        <div class="updates-feed">${Array.from({ length: 5 }).map(updateRowSkeletonHtml).join('')}</div>
        <aside class="updates-aside"><div class="skeleton" style="height:300px;border-radius:22px" aria-hidden="true"></div></aside>
      </div>`;
  }

  function updateRowHtml(app) {
    const d = new Date(app.published_at || app.updated_at || Date.now());
    const valid = Number.isFinite(d.getTime());
    const day = valid ? String(d.getDate()) : '—';
    const month = valid ? `${d.getFullYear()} · ${pad2(d.getMonth() + 1)}` : '—';
    const isNew = app.change === 'new' || !app.previous_version;
    const verHtml = isNew
      ? `<span class="update-ver is-new">首次收录 · ${esc(formatVersion(app.version))}</span>`
      : `<span class="update-ver"><span class="prev">${esc(formatVersion(app.previous_version))}</span><span class="arr">→</span>${esc(formatVersion(app.version))}</span>`;
    return `<article class="update-row">
      <div class="update-date"><span class="update-day">${esc(day)}</span><span class="update-month">${esc(month)}</span></div>
      <div class="update-main">
        <button class="app-icon md" type="button" data-action="open-app" data-slug="${esc(app.slug)}" aria-label="查看 ${esc(app.name)} 详情"><img src="${esc(app.icon)}" alt="" width="46" height="46" loading="lazy"></button>
        <div class="update-copy">
          <div class="update-title">
            <h3><button class="update-name" type="button" data-action="open-app" data-slug="${esc(app.slug)}">${esc(app.name)}</button></h3>
            ${verHtml}
          </div>
          <p class="update-summary">${esc(app.summary)}</p>
        </div>
        <div class="update-side">
          <div class="update-side-row">${sourceTag(app.source, true)}<span class="foot-time">${esc(relativeTime(app.published_at))}</span></div>
          <button class="btn btn-soft btn-sm" type="button" data-action="install-guide" data-slug="${esc(app.slug)}">${icon('download')} 安装</button>
        </div>
      </div>
    </article>`;
  }

  function renderUpdates() {
    const view = byId('view');
    const u = state.updates;
    if (!view) return;
    state.viewError = false;
    const c = state.status ? state.status.counts : null;
    const last = state.status ? state.status.last_sync : null;
    const hasMore = u.items.length < u.total;
    const feed = u.items.length
      ? u.items.map(updateRowHtml).join('')
      : `<div class="empty-state"><div class="empty-art">${icon('sparkles')}</div><h3>还没有可展示的发布记录</h3><p>先完成一次同步，最新版本会出现在这里。</p><button class="btn btn-dark" type="button" data-action="sync">${icon('refresh')} 立即同步</button></div>`;

    view.innerHTML = `${updatesHeadHtml(u.week_count || 0)}
      <div class="updates-layout">
        <div class="updates-feed">
          ${feed}
          ${hasMore ? `<div class="load-more-wrap"><button class="btn btn-outline" type="button" data-action="load-more-updates">加载更多更新 <span style="color:var(--muted);font-weight:600">还有 ${u.total - u.items.length} 个</span></button></div>` : ''}
        </div>
        <aside class="updates-aside">
          <div class="sticky-card week-card">
            <p class="eyebrow">本周速览</p>
            <div class="week-num">${u.week_count || 0}</div>
            <p class="week-label">个应用在过去 7 天发布了新版本</p>
            <div class="week-divider"></div>
            <div class="mini-stat-row"><span>已收录应用</span><b>${c ? c.apps : '—'}</b></div>
            <div class="mini-stat-row"><span>可用下载资源</span><b>${c ? c.resources : '—'}</b></div>
            <div class="mini-stat-row"><span>最近同步</span><b>${last && last.finished_at ? esc(relativeTime(last.finished_at)) : '—'}</b></div>
            <button class="btn btn-accent btn-block" type="button" data-action="sync">${icon('refresh')} 立即检查更新</button>
          </div>
          <p class="side-note">版本日期取自上游发布时间。GitHub 项目按 Release 的最新正式版统计；Flathub 应用按 AppStream 中的稳定版本统计；官方渠道按厂商更新接口返回的版本号统计。</p>
        </aside>
      </div>`;
  }

  async function loadUpdates({ skeleton = false } = {}) {
    const seq = ++state.updatesSeq;
    if (skeleton || !state.updates.loaded) {
      state.viewError = false;
      byId('view').innerHTML = updatesSkeletonHtml();
      updateChrome();
    }
    let data;
    try {
      data = await api(`/api/updates?limit=${UPDATE_PAGE}&offset=0`);
    } catch (err) {
      if (seq === state.updatesSeq && state.route === 'updates') renderViewError(err);
      return;
    }
    if (seq !== state.updatesSeq || state.route !== 'updates') return;
    state.updates = { items: data.items, total: data.total, week_count: data.week_count, loaded: true, loadingMore: false };
    renderUpdates();
  }

  async function loadMoreUpdates(button) {
    const u = state.updates;
    if (u.loadingMore || u.items.length >= u.total) return;
    u.loadingMore = true;
    if (button) { button.disabled = true; button.classList.add('is-loading'); }
    try {
      const data = await api(`/api/updates?limit=${UPDATE_PAGE}&offset=${u.items.length}`);
      const seen = new Set(u.items.map((a) => a.slug));
      data.items.forEach((a) => { if (!seen.has(a.slug)) u.items.push(a); });
      u.total = data.total;
      u.week_count = data.week_count;
      u.loadingMore = false;
      if (state.route === 'updates') renderUpdates();
    } catch (err) {
      u.loadingMore = false;
      if (button) { button.disabled = false; button.classList.remove('is-loading'); }
      showToast(err.message || '加载更多失败', 'error');
    }
  }

  // ───────────────────────────── resources ─────────────────────────────
  function resourcesHeadHtml() {
    return `<header class="page-head">
      <div>
        <p class="eyebrow"><span class="eyebrow-line"></span>Resource manager</p>
        <h1 class="page-title">资源管理器</h1>
        <p class="page-lede">每个应用的最新版本下载链接都集中在这里。客户端通过 <code>GET /api/resources</code> 读取这份清单，选定资源后下载、校验，再调用系统包管理器安装。</p>
      </div>
      <div class="page-actions">
        <button class="btn btn-outline" type="button" data-action="copy-api">${icon('copy')} 复制 API 地址</button>
        <button class="btn btn-dark" type="button" data-action="install-guide">${icon('terminal')} 获取客户端</button>
      </div>
    </header>`;
  }

  function statsHtml(stats, facets) {
    const kindsCount = facets && facets.kinds ? facets.kinds.length : 0;
    const pct = stats ? Math.round((stats.verification_ratio || 0) * 100) : 0;
    const note = stats
      ? `${stats.sha256_verified || 0} 个 SHA-256${stats.signed_verified ? ` · ${stats.signed_verified} 个仓库签名` : ''}`
      : '正在统计';
    const bars = '<div class="stat-deco" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span></div>';
    return `<div class="stat-grid">
      <div class="stat-card">${bars}
        <span class="stat-label">下载资源</span>
        <span class="stat-num">${stats ? stats.resources : '—'}</span>
        <span class="stat-note">覆盖 ${kindsCount} 种安装格式</span>
      </div>
      <div class="stat-card">${bars}
        <span class="stat-label">覆盖应用</span>
        <span class="stat-num">${stats ? stats.apps : '—'}</span>
        <span class="stat-note">每个应用仅保留最新版本链接</span>
      </div>
      <div class="stat-card">${bars}
        <span class="stat-label">可下载体积</span>
        <span class="stat-num">${stats ? formatBytes(stats.total_size, '0') : '—'}</span>
        <span class="stat-note">不含 Flatpak 按需下载内容</span>
      </div>
      <div class="stat-card stat-accent">
        <span class="stat-label">校验覆盖</span>
        <span class="stat-num">${pct}<span class="stat-unit">%</span></span>
        <span class="stat-note">${esc(note)}</span>
      </div>
    </div>`;
  }

  function resourcesSkeletonHtml() {
    return `${resourcesHeadHtml()}
      <div class="stat-grid">${Array.from({ length: 4 }).map(() => '<div class="skeleton" style="height:142px;border-radius:20px" aria-hidden="true"></div>').join('')}</div>
      <div class="panel resources-panel" aria-hidden="true">
        <div class="panel-head"><div class="skeleton sk-line" style="width:170px;height:20px"></div><div class="skeleton sk-line" style="width:100%;height:36px"></div></div>
        ${Array.from({ length: 7 }).map(() => `<div class="sk-table-row"><div class="sk-row"><span class="skeleton" style="width:38px;height:38px;border-radius:11px;flex:none"></span><div style="flex:1"><div class="skeleton sk-line w60"></div><div class="skeleton sk-line w80" style="height:9px;margin-top:7px"></div></div></div><div class="skeleton sk-line"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line"></div><div class="skeleton sk-line"></div></div>`).join('')}
      </div>`;
  }

  function filterOptions(items, selected, allLabel, labeler) {
    const opts = [`<option value=""${selected === '' ? ' selected' : ''}>${esc(allLabel)}</option>`];
    (items || []).forEach((item) => {
      const value = String(item.id);
      const label = labeler ? labeler(item) : item.id;
      opts.push(`<option value="${esc(value)}"${String(selected) === value ? ' selected' : ''}>${esc(label)}${item.count != null ? ` (${item.count})` : ''}</option>`);
    });
    return opts.join('');
  }

  function verificationBadge(verification) {
    if (verification === 'sha256') return `<span class="verify verify-sha" title="已提供 SHA-256 摘要，客户端下载后会逐字节校验">${icon('shield')}SHA-256</span>`;
    if (verification === 'signed') return `<span class="verify verify-signed" title="由 Flathub 仓库 GPG 签名，Flatpak 在安装时校验">${icon('shield')}GPG 签名</span>`;
    return `<span class="verify verify-none" title="上游未提供校验摘要">${icon('info')}未提供</span>`;
  }

  function resourceRowHtml(r) {
    const sizeText = r.size > 0 ? formatBytes(r.size) : '按需下载';
    const sizeTitle = r.size > 0 ? `${Number(r.size).toLocaleString('en-US')} 字节` : '由 Flatpak 运行环境按需下载';
    return `<tr>
      <td>
        <div class="res-app">
          <button class="app-icon sm" type="button" data-action="open-app" data-slug="${esc(r.app_slug)}" aria-label="查看 ${esc(r.app_name)} 详情"><img src="${esc(r.app_icon)}" alt="" width="38" height="38" loading="lazy"></button>
          <div class="res-app-text">
            <button class="res-app-name" type="button" data-action="open-app" data-slug="${esc(r.app_slug)}">${esc(r.app_name)}</button>
            <span class="res-file" title="${esc(r.name)}">${esc(r.name)}</span>
          </div>
        </div>
      </td>
      <td>${kindBadge(r.kind)}</td>
      <td><span class="arch-chip" title="${esc(KIND_LONG[r.kind] || '')}">${esc(ARCH_LABELS[r.arch] || r.arch)}</span></td>
      <td class="num-cell" title="${esc(sizeTitle)}">${esc(sizeText)}</td>
      <td>${verificationBadge(r.verification)}</td>
      <td class="time-cell" title="链接最近一次校验：${esc(formatDateTime(r.updated_at))}">${esc(relativeTime(r.updated_at))}</td>
      <td class="actions-cell">
        <button class="icon-btn" type="button" data-action="copy-link" data-copy="${esc(r.url)}" title="复制下载链接" aria-label="复制 ${esc(r.name)} 的下载链接">${icon('link')}</button>
        <button class="icon-btn" type="button" data-action="copy-install" data-slug="${esc(r.app_slug)}" data-name="${esc(r.app_name)}" title="复制安装命令" aria-label="复制 ${esc(r.app_name)} 的安装命令">${icon('terminal')}</button>
        <a class="icon-btn" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" title="直接下载" aria-label="直接下载 ${esc(r.name)}">${icon('download')}</a>
      </td>
    </tr>`;
  }

  function renderResources(opts = {}) {
    const view = byId('view');
    if (!view) return;
    state.viewError = false;
    const r = state.resources;
    const f = r.filters;
    const stats = r.stats || { resources: 0, apps: 0, total_size: 0, verification_ratio: 0 };
    const facets = r.facets || { kinds: [], arches: [], sources: [], categories: [] };
    const s = state.status;
    const firstSync = !!(s && s.sync.running && r.total === 0);

    const sourceOpts = filterOptions(facets.sources, f.source, '全部来源', (it) => SOURCE_NAMES[it.id] || it.name || it.id);
    const kindOpts = filterOptions(facets.kinds, f.kind, '全部格式', (it) => KIND_LABELS[it.id] || it.id);
    const archItems = (facets.arches || []).map((a) => ({ id: a.id, count: a.count }));
    const archOpts = filterOptions(archItems, f.arch, '全部架构', (it) => ARCH_LABELS[it.id] || it.id);
    const sortOpts = [['recent', '最近发布优先'], ['name', '应用名称 A–Z'], ['size_desc', '体积从大到小'], ['size_asc', '体积从小到大']]
      .map(([v, l]) => `<option value="${v}"${f.sort === v ? ' selected' : ''}>${l}</option>`).join('');

    const total = r.total || 0;
    const pages = Math.max(1, Math.ceil(total / RES_PAGE_SIZE));
    const page = Math.min(Math.max(1, f.page), pages);
    f.page = page;
    const start = total ? (page - 1) * RES_PAGE_SIZE + 1 : 0;
    const end = Math.min(total, page * RES_PAGE_SIZE);
    const hasResFilter = !!(f.q.trim() || f.source || f.kind || f.arch);

    let bodyHtml;
    if (firstSync) {
      bodyHtml = `<tr><td colspan="7" class="table-empty"><div style="max-width:440px;margin:0 auto;text-align:center;padding:12px 0">
        <div class="bootstrap-sun" style="color:var(--ink);margin:0 auto 12px;animation:spin 8s linear infinite">${icon('refresh')}</div>
        <h3 style="margin:0 0 6px;font-size:15px;color:var(--ink)">资源库正在建立</h3>
        <p style="margin:0 0 14px;font-size:12.5px;color:var(--muted);line-height:1.7">首次同步正在从官方源获取版本和下载链接，完成后这张表会自动填入全部资源。</p>
        <div class="bootstrap-progress" style="margin:0 auto 8px;background:#ECE9E0"><div class="bootstrap-bar" data-sync-progress style="width:4%;background:var(--ink)"></div></div>
        <span class="bootstrap-count" data-sync-count style="color:var(--ink-2)">${s.sync.progress.done} / ${s.sync.progress.total || '…'}</span>
      </div></td></tr>`;
    } else if (r.items.length) {
      bodyHtml = r.items.map(resourceRowHtml).join('');
    } else {
      bodyHtml = `<tr><td colspan="7" class="table-empty">
        <div class="empty-state" style="padding:26px 12px">
          <div class="empty-art">${icon('layers')}</div>
          <h3>${hasResFilter ? '没有符合条件的下载资源' : '资源库还是空的'}</h3>
          <p>${hasResFilter ? '当前筛选条件下没有资源，试试放宽条件或清空筛选。' : '完成一次同步后，最新版本的全部下载链接会出现在这里。'}</p>
          ${hasResFilter ? `<button class="btn btn-dark btn-sm" type="button" data-action="clear-res-filters">${icon('refresh')} 清空筛选</button>` : `<button class="btn btn-dark btn-sm" type="button" data-action="sync">${icon('refresh')} 立即同步</button>`}
        </div></td></tr>`;
    }

    view.innerHTML = `${resourcesHeadHtml()}
      ${statsHtml(r.stats, r.facets)}
      <div class="panel resources-panel">
        <div class="panel-head">
          <div class="res-panel-top">
            <div class="panel-title"><h2>最新下载链接</h2><span class="count-pill">${firstSync ? '同步中' : `${total} 条`}</span></div>
            <span class="foot-info">客户端接口：<code>GET /api/resources</code></span>
          </div>
          <div class="filters-row">
            <div class="filter-search">${icon('search')}<input id="res-search" type="search" placeholder="筛选文件名、应用或版本…" value="${esc(f.q)}" autocomplete="off" spellcheck="false" aria-label="筛选下载资源"></div>
            <select class="control sm" id="res-source" aria-label="按软件源筛选">${sourceOpts}</select>
            <select class="control sm" id="res-kind" aria-label="按安装格式筛选">${kindOpts}</select>
            <select class="control sm" id="res-arch" aria-label="按架构筛选">${archOpts}</select>
            <select class="control sm" id="res-sort" aria-label="资源排序">${sortOpts}</select>
            ${hasResFilter ? `<button class="btn btn-ghost btn-sm" type="button" data-action="clear-res-filters">${icon('x')} 清空</button>` : ''}
          </div>
        </div>
        <div class="table-wrap">
          <table class="res-table">
            <thead><tr><th>应用 / 文件</th><th>格式</th><th>架构</th><th>文件大小</th><th>校验</th><th>最近校验</th><th style="text-align:right">操作</th></tr></thead>
            <tbody>${bodyHtml}</tbody>
          </table>
        </div>
        <div class="panel-foot">
          <span class="foot-info">${total ? `显示第 <b>${start}–${end}</b> 条，共 <b>${total}</b> 个当前资源` : '暂无可显示的下载资源'}</span>
          <div class="pager">
            <button class="pager-btn" type="button" data-action="res-page" data-page="${page - 1}" ${page <= 1 ? 'disabled' : ''} aria-label="上一页">${icon('chevron-left')}</button>
            <span class="pager-info">${page} / ${pages}</span>
            <button class="pager-btn" type="button" data-action="res-page" data-page="${page + 1}" ${page >= pages ? 'disabled' : ''} aria-label="下一页">${icon('chevron-right')}</button>
          </div>
        </div>
      </div>`;

    // Intro metrics/boot bars might have been re-rendered; refresh dynamic bits.
    updateChrome();
    if (opts.restoreFocus) {
      const input = byId('res-search');
      if (input) {
        input.focus({ preventScroll: true });
        const len = input.value.length;
        try { input.setSelectionRange(len, len); } catch (e) { /* type=search may not support in some browsers */ }
      }
    }
  }

  async function loadResources({ skeleton = false, restoreFocus = false } = {}) {
    const r = state.resources;
    const seq = ++r.seq;
    if (skeleton && !r.loaded) {
      state.viewError = false;
      byId('view').innerHTML = resourcesSkeletonHtml();
      updateChrome();
    }
    const f = r.filters;
    const params = new URLSearchParams({ limit: String(RES_PAGE_SIZE), offset: String((Math.max(1, f.page) - 1) * RES_PAGE_SIZE), sort: f.sort });
    if (f.q.trim()) params.set('q', f.q.trim());
    if (f.source) params.set('source', f.source);
    if (f.kind) params.set('kind', f.kind);
    if (f.arch) params.set('arch', f.arch);
    let data;
    try {
      data = await api(`/api/resources?${params.toString()}`);
    } catch (err) {
      if (seq === r.seq && state.route === 'resources') renderViewError(err);
      return;
    }
    if (seq !== r.seq || state.route !== 'resources') return;
    if (!data.items.length && f.page > 1 && data.total > 0) {
      f.page = Math.max(1, Math.ceil(data.total / RES_PAGE_SIZE));
      return loadResources({ restoreFocus });
    }
    r.items = data.items;
    r.total = data.total;
    r.stats = data.stats;
    r.facets = data.facets;
    r.loaded = true;
    renderResources({ restoreFocus });
  }

  function clearResourceFilters() {
    const f = state.resources.filters;
    f.q = '';
    f.source = '';
    f.kind = '';
    f.arch = '';
    f.sort = 'recent';
    f.page = 1;
    loadResources({ skeleton: false });
  }

  function jumpToResourcesPage(page) {
    const f = state.resources.filters;
    const pages = Math.max(1, Math.ceil(state.resources.total / RES_PAGE_SIZE));
    f.page = Math.min(Math.max(1, page), pages);
    loadResources({ skeleton: false }).then(() => {
      const panel = $('.resources-panel');
      if (panel) window.scrollTo({ top: Math.max(0, panel.getBoundingClientRect().top + window.scrollY - 86), behavior: 'smooth' });
    });
  }

  // ───────────────────────────── activity ─────────────────────────────
  function activityHeadHtml() {
    return `<header class="page-head">
      <div>
        <p class="eyebrow"><span class="eyebrow-line"></span>System pulse</p>
        <h1 class="page-title">同步与安装动态</h1>
        <p class="page-lede">每次从官方源抓取版本与下载链接都会留下记录；客户端下载并安装应用后，结果也会实时回传到这里。</p>
      </div>
    </header>`;
  }

  function activitySkeletonHtml() {
    return `${activityHeadHtml()}
      <div class="activity-layout">
        <div class="activity-main">
          <div class="skeleton" style="height:330px;border-radius:22px" aria-hidden="true"></div>
          <div class="skeleton" style="height:220px;border-radius:22px" aria-hidden="true"></div>
        </div>
        <aside class="activity-aside"><div class="skeleton" style="height:330px;border-radius:22px" aria-hidden="true"></div></aside>
      </div>`;
  }

  function syncRunHtml(run) {
    const meta = SYNC_STATUS[run.status] || { label: run.status, icon: 'info' };
    const trigger = TRIGGER_LABELS[run.trigger] || run.trigger || '同步';
    const iconName = run.status === 'ok' ? 'check' : meta.icon;
    let summary;
    if (run.status === 'running') {
      summary = `正在检查 <b>${run.apps_total}</b> 个应用的最新版本…`;
    } else {
      const parts = [`检查了 <b>${run.apps_total}</b> 个应用：<b>${run.apps_ok}</b> 个成功`];
      if (run.apps_failed > 0) parts[0] += `、<b>${run.apps_failed}</b> 个失败`;
      parts[0] += '。';
      if (run.new_apps > 0) parts.push(`首次收录 <b>${run.new_apps}</b> 个应用。`);
      if (run.new_releases > 0) parts.push(`发现 <b>${run.new_releases}</b> 个新版本。`);
      parts.push(`当前资源库共 <b>${run.resources_total}</b> 个下载资源。`);
      summary = parts.join('');
    }
    const when = run.finished_at || run.started_at;
    const duration = run.status === 'running' ? '' : ` · 耗时 ${(Math.max(0, run.duration_ms || 0) / 1000).toFixed(1)}s`;

    let changesHtml = '';
    const changes = Array.isArray(run.changes) ? run.changes : [];
    if (changes.length) {
      const shown = changes.slice(0, 6);
      changesHtml = `<div class="sync-changes">${shown.map((c) => `<button class="change-chip ${c.change === 'update' ? 'update' : 'new'}" type="button" data-action="open-app" data-slug="${esc(c.slug)}"><span class="cc-tag">${c.change === 'update' ? '更新' : '新增'}</span>${esc(c.name)}${c.version ? ` <span style="color:var(--muted);font-family:var(--font-display);font-size:10.5px">v${esc(c.version)}</span>` : ''}</button>`).join('')}${changes.length > shown.length ? `<span class="change-chip" style="cursor:default">+${changes.length - shown.length} 项</span>` : ''}</div>`;
    }

    let errorsHtml = '';
    const errors = Array.isArray(run.errors) ? run.errors : [];
    if (errors.length) {
      const shown = errors.slice(0, 3);
      errorsHtml = `<div class="sync-errors">${shown.map((e) => `<div><b>${esc(e.name || e.slug || '上游')}</b>：${esc(e.message || '未知错误')}</div>`).join('')}${errors.length > shown.length ? `<div>另有 ${errors.length - shown.length} 个错误未展开</div>` : ''}</div>`;
    }

    return `<div class="sync-item">
      <div class="sync-icon ${esc(run.status)}">${icon(iconName)}</div>
      <div class="sync-body">
        <div class="sync-top">
          <span class="sync-trigger">${esc(trigger)}</span>
          ${statusBadge(run.status, meta.label)}
          <span class="sync-time" title="${esc(formatDateTime(when))}">${esc(relativeTime(when))}${esc(duration)}</span>
        </div>
        <p class="sync-summary">${summary}</p>
        ${changesHtml}${errorsHtml}
      </div>
    </div>`;
  }

  function installEventHtml(ev) {
    const meta = INSTALL_STATUS[ev.status] || { label: ev.status || '已记录', short: '记录', icon: 'info' };
    const actionLabel = ev.action === 'install' ? '安装' : ev.action === 'download' ? '下载' : ev.action === 'uninstall' ? '卸载' : esc(ev.action || '操作');
    const statusClass = ev.status === 'success' ? 'ok' : ev.status === 'failed' ? 'error' : '';
    const iconName = ev.status === 'success' ? 'check' : ev.status === 'failed' ? 'alert' : 'terminal';
    const resource = ev.resource_name ? `<code title="${esc(ev.resource_name)}">${esc(truncate(ev.resource_name, 46))}</code>` : '';
    const metaLine = [resource, ev.kind ? kindBadge(ev.kind) : '', ev.message ? `<span>${esc(truncate(ev.message, 110))}</span>` : ''].filter(Boolean).join(' ');
    return `<div class="install-item">
      <div class="sync-icon ${statusClass === 'error' ? 'error' : ''}">${icon(iconName)}</div>
      <div class="install-main">
        <div class="install-title">
          <span>${esc(ev.app_name || ev.app_slug || '未知应用')}</span>
          ${ev.version ? `<span class="ver">${esc(formatVersion(ev.version))}</span>` : ''}
          ${statusBadge(ev.status, meta.label)}
        </div>
        <p class="install-sub">${actionLabel}${metaLine ? ` ${metaLine}` : ''}</p>
        <p class="install-sub">来自客户端 <code>${esc(ev.client_id || '未知设备')}</code>${ev.client_os ? ` · ${esc(ev.client_os)}` : ''}</p>
      </div>
      <div class="install-meta" title="${esc(formatDateTime(ev.created_at))}">${esc(relativeTime(ev.created_at))}<br>${esc(formatShortDateTime(ev.created_at))}</div>
    </div>`;
  }

  function engineCardHtml() {
    const s = state.status;
    const sync = s ? s.sync : null;
    const running = !!(sync && sync.running);
    const last = s ? s.last_sync : null;
    const rate = sync ? sync.github_rate : null;
    const intervalMin = sync ? Math.round((sync.interval_seconds || 1800) / 60) : 30;
    const ratePct = rate && rate.limit ? Math.max(3, Math.min(100, Math.round((rate.remaining / rate.limit) * 100))) : 0;
    const low = rate && rate.remaining <= Math.max(5, (rate.limit || 60) * 0.15);
    return `<div class="sticky-card engine-card">
      <p class="eyebrow">同步引擎</p>
      <div style="height:10px"></div>
      <div class="sys-row"><span>运行状态</span><b><span class="live${running ? '' : ' is-off'}">${running ? '正在同步' : '空闲'}</span></b></div>
      <div class="sys-row"><span>自动同步间隔</span><b>${intervalMin} 分钟</b></div>
      <div class="sys-row"><span>下次自动同步</span><b>${sync && sync.next_sync_at ? esc(futureTime(sync.next_sync_at)) : '—'}</b></div>
      <div class="sys-row"><span>上次同步耗时</span><b>${last && last.finished_at ? `${(Math.max(0, last.duration_ms || 0) / 1000).toFixed(1)} 秒` : '—'}</b></div>
      <div class="sys-row"><span>GitHub API 配额</span><b>${rate ? `${rate.remaining} / ${rate.limit}` : '尚未读取'}</b></div>
      <div class="quota-bar${low ? ' is-low' : ''}" title="当前 GitHub API 小时配额剩余"><span style="width:${ratePct}%"></span></div>
      <p class="mini-note">未设置令牌时 GitHub API 每小时仅允许 60 次请求，定时同步会自动使用条件请求节省配额。想更快刷新，可设置 <code>GITHUB_TOKEN</code> 后重启服务。</p>
    </div>`;
  }

  function renderActivity() {
    const view = byId('view');
    const data = state.activity;
    if (!view || !data) return;
    state.viewError = false;
    const runs = data.sync_runs || [];
    const installs = data.installs || [];
    const runsHtml = runs.length
      ? runs.map(syncRunHtml).join('')
      : `<div class="empty-state"><div class="empty-art">${icon('activity')}</div><h3>还没有同步记录</h3><p>点击「立即同步」，第一次抓取结果会记录在这里。</p><button class="btn btn-dark" type="button" data-action="sync">${icon('refresh')} 立即同步</button></div>`;
    const installsHtml = installs.length
      ? installs.map(installEventHtml).join('')
      : `<div class="install-empty">
          <div class="empty-art">${icon('terminal')}</div>
          <h3>还没有客户端安装记录</h3>
          <p>在 Linux 电脑上装好客户端并执行一次安装，结果会自动回传到这里。</p>
          <button class="btn btn-soft btn-sm" type="button" data-action="install-guide">${icon('code')} 查看接入命令</button>
        </div>`;

    view.innerHTML = `${activityHeadHtml()}
      <div class="activity-layout">
        <div class="activity-main">
          <section class="panel">
            <div class="panel-head">
              <div class="panel-title"><h2>同步记录</h2><span class="count-pill">${data.totals ? data.totals.sync_runs : runs.length} 次</span></div>
              <span class="foot-info">最新在前</span>
            </div>
            <div class="sync-list">${runsHtml}</div>
          </section>
          <section class="panel">
            <div class="panel-head">
              <div class="panel-title"><h2>客户端安装记录</h2><span class="count-pill">${data.totals ? data.totals.installs : installs.length} 条</span></div>
              <span class="foot-info">由客户端上报</span>
            </div>
            <div class="install-list">${installsHtml}</div>
          </section>
        </div>
        <aside class="activity-aside">${engineCardHtml()}</aside>
      </div>`;
    updateChrome();
  }

  async function loadActivity({ skeleton = false } = {}) {
    const seq = ++state.activitySeq;
    if (skeleton || !state.activity) {
      state.viewError = false;
      byId('view').innerHTML = activitySkeletonHtml();
      updateChrome();
    }
    let data;
    try {
      data = await api('/api/activity?limit=10');
    } catch (err) {
      if (seq === state.activitySeq && state.route === 'activity') renderViewError(err);
      return;
    }
    if (seq !== state.activitySeq || state.route !== 'activity') return;
    state.activity = data;
    renderActivity();
  }

  // ───────────────────────────── web search (全网搜索) ─────────────────────────────
  const ws = state.websearch;

  function stopWebSearchPoll() {
    if (ws.timer) {
      window.clearTimeout(ws.timer);
      ws.timer = null;
    }
  }

  function resetWebSearch() {
    stopWebSearchPoll();
    ws.seq += 1;
    ws.id = 0; ws.query = ''; ws.record = null; ws.error = ''; ws.renderedKey = '';
  }

  function wsStatusChip(status) {
    const meta = WS_STATUS[status] || { label: status, tone: 'muted' };
    return `<span class="ws-status ${esc(meta.tone)}">${esc(meta.label)}</span>`;
  }

  function wsCandidateHtml(record, c, idx) {
    const srcLabel = c.source === 'flathub' ? 'Flathub' : (c.source === 'github' ? 'GitHub' : (SOURCE_SHORT[c.source] || c.source || '来源'));
    const meta = [];
    if (c.stars > 0) meta.push(`★ ${Number(c.stars).toLocaleString('en-US')}`);
    if (c.source === 'github') {
      if (c.has_linux_assets) meta.push(`Linux 安装包：${(c.asset_kinds || []).map((k) => KIND_LABELS[k] || k).join(' / ') || '可用'}`);
      else meta.push('未发现 Linux 安装包');
      if (c.version) meta.push(`v${c.version}`);
    }
    if (c.verified) meta.push('已验证开发者');
    const pct = Math.round((Number(c.score) || 0) * 100);
    return `<div class="ws-cand">
      <div class="ws-cand-main">
        <div class="ws-cand-title"><strong>${esc(c.name || c.ref)}</strong><span class="source-tag ${esc(c.source)}">${esc(srcLabel)}</span>${c.match === 'strong' ? '<span class="ws-cand-badge">高匹配</span>' : ''}<span class="ws-cand-score" title="匹配度">${pct}%</span></div>
        <div class="ws-cand-sub">${esc(c.ref || '')}${meta.length ? ' · ' + esc(meta.join(' · ')) : ''}</div>
        ${c.summary ? `<p class="ws-cand-sum">${esc(c.summary)}</p>` : ''}
      </div>
      <div class="ws-cand-actions">
        ${c.url ? `<a class="icon-btn" href="${esc(c.url)}" target="_blank" rel="noopener noreferrer" title="查看项目主页" aria-label="查看 ${esc(c.name || c.ref)} 的主页">${icon('external')}</a>` : ''}
        <button class="btn btn-dark btn-sm" type="button" data-action="ws-resolve" data-id="${record.id}" data-index="${idx}">${icon('download')} 导入</button>
      </div>
    </div>`;
  }

  function wsBodyHtml() {
    if (ws.error) {
      return `<div class="ws-error" role="alert">${icon('alert')}<div><strong>全网搜索没有完成</strong><span>${esc(ws.error)}</span></div></div>`;
    }
    const record = ws.record;
    if (!record) {
      return `<div class="ws-loading"><span class="ws-spinner"></span><span>正在全网搜索 GitHub 与 Flathub…</span></div>`;
    }
    const active = ['pending', 'searching'].includes(record.status);
    const cands = Array.isArray(record.candidates) ? record.candidates : [];
    const parts = [];
    if (active) {
      parts.push(`<div class="ws-loading"><span class="ws-spinner"></span><span>正在搜索 GitHub 与 Flathub，并检查 Linux 安装包…</span></div>`);
    } else {
      parts.push(`<div class="ws-row">${wsStatusChip(record.status)}${record.message ? `<span class="ws-msg">${esc(record.message)}</span>` : ''}</div>`);
    }
    if (record.resolved_slug && ['exists', 'imported'].includes(record.status)) {
      parts.push(`<div class="ws-result">
          <div class="ws-result-info"><span class="ws-result-name">${icon('check')} ${esc(record.resolved_name || record.resolved_slug)}</span><code>lumen install ${esc(record.resolved_slug)}</code></div>
          <button class="btn btn-dark btn-sm" type="button" data-action="ws-open-app" data-slug="${esc(record.resolved_slug)}">查看应用 ${icon('arrow-right')}</button>
        </div>`);
    }
    if (cands.length && ['candidates', 'not_found'].includes(record.status)) {
      parts.push(`<div class="ws-cands"><p class="ws-cands-label">全网候选（${cands.length}）· 点击「导入」即同步最新安装包</p>${cands.map((c, i) => wsCandidateHtml(record, c, i)).join('')}</div>`);
    }
    if (['candidates', 'not_found', 'failed', 'dismissed'].includes(record.status)) {
      parts.push(`<div class="ws-url-row">
          <input id="ws-url-input" type="text" maxlength="500" placeholder="也可以粘贴 GitHub 仓库 / Flathub 页面 / 安装包直链" autocomplete="off" spellcheck="false" aria-label="补充参考链接">
          <button class="btn btn-soft btn-sm" type="button" data-action="ws-resolve-url" data-id="${record.id}">${icon('link')} 按链接导入</button>
        </div>`);
    }
    return parts.join('');
  }

  function wsModalHtml() {
    const record = ws.record;
    const canRetry = record && !['pending', 'searching'].includes(record.status) && record.status !== 'imported';
    return `<div class="layer">
      <div class="overlay" data-action="close-layer"></div>
      <div class="modal ws-modal" role="dialog" aria-modal="true" aria-labelledby="ws-title" tabindex="-1">
        <button class="icon-btn modal-close" type="button" data-action="close-layer" aria-label="关闭">${icon('x')}</button>
        <div class="ws-head">
          <span class="ws-badge">${icon('globe')}</span>
          <div class="ws-head-copy">
            <p class="eyebrow">全网搜索</p>
            <h2 class="ws-title" id="ws-title">「${esc(ws.query)}」</h2>
            <p class="ws-sub">目录里没有？去 GitHub 与 Flathub 找官方 Linux 安装包，找到后自动补进资源库。</p>
          </div>
        </div>
        <div class="ws-body" id="ws-body">${wsBodyHtml()}</div>
        <div class="ws-foot">
          <p class="ws-note">${icon('info')} 每次全网搜索都会记入服务端，本地任务会定时拉取新记录，把还没收录的软件补进目录。</p>
          <div class="ws-actions">
            ${canRetry ? `<button class="btn btn-ghost btn-sm" type="button" data-action="ws-retry" data-id="${record.id}">${icon('refresh')} 重新搜索</button>` : ''}
            <button class="btn btn-outline btn-sm" type="button" data-action="close-layer">关闭</button>
          </div>
        </div>
      </div>
    </div>`;
  }

  function renderWebSearchModal({ force = false } = {}) {
    if (!state.layer || state.layer.type !== 'websearch') return;
    const root = byId('modal-root');
    if (!root) return;
    const record = ws.record;
    const key = `${ws.error}|${record ? `${record.id}:${record.status}:${record.message || ''}:${(record.candidates || []).length}` : 'none'}`;
    if (!force && key === ws.renderedKey && byId('ws-body')) return;
    const hadFocus = root.contains(document.activeElement);
    ws.renderedKey = key;
    root.innerHTML = wsModalHtml();
    const modal = $('.ws-modal', root);
    if (modal && (force || hadFocus)) modal.focus({ preventScroll: true });
  }

  async function openWebSearch(query) {
    const q = String(query || '').trim();
    if (!q) {
      showToast('先在搜索框输入软件名称，再点全网搜索', 'error');
      const input = byId('global-search');
      if (input) input.focus();
      return;
    }
    const returnFocus = document.activeElement;
    closeLayer({ restoreFocus: false });
    stopWebSearchPoll();
    ws.seq += 1;
    const seq = ws.seq;
    ws.id = 0; ws.query = q; ws.record = null; ws.error = ''; ws.renderedKey = '';
    state.layer = { type: 'websearch', lastFocus: returnFocus };
    document.documentElement.classList.add('no-scroll');
    renderWebSearchModal({ force: true });
    try {
      const res = await api('/api/websearch', { method: 'POST', body: { query: q } });
      if (seq !== ws.seq || !state.layer || state.layer.type !== 'websearch') return;
      applyWebSearchRecord(seq, res.search || null);
    } catch (err) {
      if (seq !== ws.seq || !state.layer || state.layer.type !== 'websearch') return;
      ws.error = err.message || '全网搜索请求失败，请稍后重试';
      renderWebSearchModal();
    }
  }

  function applyWebSearchRecord(seq, record) {
    ws.record = record || null;
    if (record && record.id) ws.id = record.id;
    renderWebSearchModal();
    if (!record) return;
    if (['pending', 'searching'].includes(record.status)) {
      scheduleWebSearchPoll(seq);
      return;
    }
    stopWebSearchPoll();
    if (record.status === 'imported') {
      refreshStatus();
      if (state.route === 'explore' || state.route === 'updates') reloadCurrentView();
    }
  }

  function scheduleWebSearchPoll(seq) {
    stopWebSearchPoll();
    ws.timer = window.setTimeout(async () => {
      if (seq !== ws.seq || !state.layer || state.layer.type !== 'websearch' || !ws.id) return;
      try {
        const data = await api(`/api/websearch/${ws.id}`);
        if (seq !== ws.seq || !state.layer || state.layer.type !== 'websearch') return;
        applyWebSearchRecord(seq, data.search || ws.record);
      } catch (err) {
        if (seq !== ws.seq) return;
        ws.error = err.message || '查询搜索进度失败';
        renderWebSearchModal();
      }
    }, 1200);
  }

  async function wsResolve(id, body) {
    const seq = ++ws.seq;
    stopWebSearchPoll();
    ws.error = '';
    try {
      const res = await api(`/api/websearch/${id}/resolve`, { method: 'POST', body });
      if (seq !== ws.seq || !state.layer || state.layer.type !== 'websearch') return;
      showToast('正在导入并同步最新资源…', 'info');
      applyWebSearchRecord(seq, res.search || ws.record);
    } catch (err) {
      if (seq !== ws.seq) return;
      showToast(err.message || '导入失败，请稍后重试', 'error');
    }
  }

  async function wsRetry(id) {
    const seq = ++ws.seq;
    stopWebSearchPoll();
    ws.error = '';
    try {
      const res = await api(`/api/websearch/${id}/retry`, { method: 'POST', body: {} });
      if (seq !== ws.seq || !state.layer || state.layer.type !== 'websearch') return;
      showToast('已重新开始全网搜索', 'info');
      applyWebSearchRecord(seq, res.search || ws.record);
    } catch (err) {
      if (seq !== ws.seq) return;
      showToast(err.message || '重新搜索失败，请稍后重试', 'error');
    }
  }

  // ───────────────────────────── layers (drawer / modal) ─────────────────────────────
  function closeLayer({ restoreFocus = true } = {}) {
    if (!state.layer) return;
    const layer = state.layer;
    state.layer = null;
    if (layer.type === 'websearch') resetWebSearch();
    byId('drawer-root').innerHTML = '';
    byId('modal-root').innerHTML = '';
    document.documentElement.classList.remove('no-scroll');
    if (restoreFocus && layer.lastFocus && document.contains(layer.lastFocus)) {
      try { layer.lastFocus.focus({ preventScroll: true }); } catch (focusError) { /* ignore */ }
    }
  }

  function findAppName(slug) {
    const pools = [state.explore ? state.explore.items : null, state.heroApps, state.updates ? state.updates.items : null];
    for (const pool of pools) {
      if (!pool) continue;
      const hit = pool.find((a) => a.slug === slug);
      if (hit) return hit.name;
    }
    const resHit = (state.resources.items || []).find((it) => it.app_slug === slug);
    if (resHit) return resHit.app_name;
    const installHit = (state.activity && state.activity.installs || []).find((it) => it.app_slug === slug);
    if (installHit && installHit.app_name) return installHit.app_name;
    return slug;
  }

  function markdownLite(text) {
    let source = String(text || '').replace(/\r\n/g, '\n').replace(/<!--[\s\S]*?-->/g, '').trim();
    if (!source) return '';
    source = source.replace(/<[^>]*>/g, '').replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/\n{3,}/g, '\n\n');

    const inline = (raw) => {
      let s = esc(raw);
      s = s.replace(/`([^`\n]+)`/g, '<code>$1</code>');
      s = s.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
      s = s.replace(/\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
      s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+)/g, '$1<a href="$2" target="_blank" rel="noopener noreferrer">$2</a>');
      return s;
    };

    const lines = source.split('\n');
    const out = [];
    let inList = false;
    let inCode = false;
    let codeBuf = [];
    const closeList = () => { if (inList) { out.push('</ul>'); inList = false; } };
    for (const line of lines) {
      if (/^\s*```/.test(line)) {
        closeList();
        if (inCode) { out.push(`<pre><code>${esc(codeBuf.join('\n'))}</code></pre>`); codeBuf = []; inCode = false; }
        else { inCode = true; }
        continue;
      }
      if (inCode) { codeBuf.push(line); continue; }
      if (/^\s*$/.test(line)) { closeList(); continue; }
      const heading = line.match(/^\s{0,3}#{1,4}\s+(.*)$/);
      if (heading) { closeList(); out.push(`<h4>${inline(heading[1].replace(/\s+#+\s*$/, ''))}</h4>`); continue; }
      const bullet = line.match(/^\s*[-*+]\s+(.*)$/);
      if (bullet) { if (!inList) { out.push('<ul>'); inList = true; } out.push(`<li>${inline(bullet[1])}</li>`); continue; }
      closeList();
      out.push(`<p>${inline(line)}</p>`);
    }
    if (inCode) out.push(`<pre><code>${esc(codeBuf.join('\n'))}</code></pre>`);
    closeList();
    return out.join('');
  }

  function drawerShellHtml(contentHtml, mode, message) {
    const head = `<div class="drawer-head"><span class="eyebrow"><span class="eyebrow-line"></span>应用详情</span><button class="icon-btn" type="button" data-action="close-layer" aria-label="关闭详情">${icon('x')}</button></div>`;
    if (mode === 'loading') {
      return `<div class="layer"><div class="overlay" data-action="close-layer"></div><aside class="drawer" role="dialog" aria-modal="true" aria-label="应用详情" tabindex="-1">${head}<div class="drawer-scroll"><div class="drawer-loading" aria-hidden="true"><div class="sk-row"><span class="skeleton" style="width:92px;height:92px;border-radius:25px;flex:none"></span><div style="flex:1"><div class="skeleton sk-line w60" style="height:26px;margin-bottom:10px"></div><div class="skeleton sk-line w40"></div></div></div><div class="skeleton sk-line w80" style="height:16px;margin-top:10px"></div><div class="skeleton sk-line w100"></div><div class="skeleton sk-line w100"></div><div class="skeleton sk-line w60"></div><div class="skeleton" style="height:48px;border-radius:14px;margin-top:8px"></div><div class="skeleton" style="height:150px;border-radius:16px;margin-top:12px"></div></div></div></aside></div>`;
    }
    return `<div class="layer"><div class="overlay" data-action="close-layer"></div><aside class="drawer" role="dialog" aria-modal="true" aria-label="应用详情" tabindex="-1">${head}<div class="drawer-scroll"><div class="drawer-error"><div class="empty-art" style="margin:0 auto 12px">${icon('alert')}</div><h3 style="margin:0 0 6px;font-size:16px">加载应用详情失败</h3><p style="margin:0 0 14px;font-size:12.5px;color:var(--muted)">${esc(message || '请稍后重试')}</p><button class="btn btn-dark" type="button" data-action="retry-drawer" data-slug="${esc(contentHtml || '')}">${icon('refresh')} 重试</button></div></div></aside></div>`;
  }

  function drawerHtml(data) {
    const app = data.app;
    const resources = data.resources || [];
    const releases = data.releases || [];
    const totalSize = resources.reduce((sum, r) => sum + (Number(r.size) || 0), 0);
    const notes = app.release_notes || ((releases.find((r) => r.is_current) || {}).notes) || '';
    const notesHtml = notes.trim()
      ? `<div class="release-notes">${markdownLite(notes)}</div>`
      : `<p class="empty-note">${app.source === 'flathub' ? 'Flathub 通过 AppStream 元数据提供版本，上游暂未附带逐版本更新日志。' : (app.source === 'vendor' ? '该应用来自厂商官方更新接口，未附带逐版本更新说明，可前往发布页面查看。' : (app.source === 'direct' ? '该应用由全网搜索中提交的安装包直链导入，未接入上游版本接口，不会自动跟踪新版本。' : '上游发布说明为空，建议前往发布页面查看完整说明。'))}</p>`;
    const history = releases.length > 1
      ? `<div class="history">${releases.slice(0, 7).map((r) => `<span class="history-item${r.is_current ? ' current' : ''}" title="${esc(r.published_at ? formatDate(r.published_at) : '')}">${esc(formatVersion(r.version))}${r.is_current ? ' · 当前' : ''}</span>`).join('')}</div>`
      : '';
    const dlRows = resources.length
      ? resources.map((r) => {
          const meta = [
            `<span>${esc(ARCH_LABELS[r.arch] || r.arch)}</span>`,
            `<span>${r.size > 0 ? esc(formatBytes(r.size)) : '按需下载'}</span>`,
            r.verification === 'sha256' ? '<span class="ok">SHA-256 已提供</span>' : r.verification === 'signed' ? '<span class="ok">GPG 签名校验</span>' : '<span>未提供校验</span>',
          ].join('<span>·</span>');
          return `<div class="dl-row">
            ${kindBadge(r.kind)}
            <div class="dl-main"><span class="dl-name" title="${esc(r.name)}">${esc(r.name)}</span><span class="dl-meta">${meta}</span></div>
            <button class="icon-btn" type="button" data-action="copy-link" data-copy="${esc(r.url)}" title="复制下载链接" aria-label="复制 ${esc(r.name)} 的下载链接">${icon('link')}</button>
            <a class="icon-btn" href="${esc(r.url)}" target="_blank" rel="noopener noreferrer" title="直接下载" aria-label="下载 ${esc(r.name)}">${icon('download')}</a>
          </div>`;
        }).join('')
      : `<p class="empty-note">该应用的最新版本暂时没有可用的下载资源。${app.sync_status === 'error' ? '上次同步出错：' + esc(app.sync_error || '') : ''}</p>`;

    const homepage = app.homepage
      ? `<a class="btn btn-outline btn-lg" href="${esc(app.homepage)}" target="_blank" rel="noopener noreferrer">${icon('external')} 访问官网</a>`
      : '';
    const releaseLink = app.release_url
      ? `<a href="${esc(app.release_url)}" target="_blank" rel="noopener noreferrer">发布页面 ${icon('external')}</a>`
      : '';
    const license = app.license || '未标注';
    const infoCells = [
      ['发布时间', app.published_at ? formatDate(app.published_at) : '—'],
      ['软件许可', license],
      ['安装资源', `${resources.length} 个`],
      ['下载体积', totalSize > 0 ? formatBytes(totalSize) : '按需下载'],
    ].map(([label, value]) => `<div class="info-cell"><span>${esc(label)}</span><b>${esc(value)}</b></div>`).join('');

    return `<div class="layer">
      <div class="overlay" data-action="close-layer"></div>
      <aside class="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" tabindex="-1">
        <div class="drawer-head">
          <span class="eyebrow"><span class="eyebrow-line"></span>应用详情</span>
          <button class="icon-btn" type="button" data-action="close-layer" aria-label="关闭详情">${icon('x')}</button>
        </div>
        <div class="drawer-scroll">
          <div class="drawer-hero">
            <span class="app-icon xl"><img src="${esc(app.icon)}" alt="${esc(app.name)} 图标" width="92" height="92"></span>
            <div class="drawer-title">
              <h2 id="drawer-title">${esc(app.name)}</h2>
              <p class="drawer-pub">${esc(app.publisher || '未知开发者')} · ${esc(app.category)}</p>
              <div class="drawer-tags">
                ${sourceTag(app.source)}
                ${app.version ? `<span class="version-chip">最新版 ${esc(formatVersion(app.version))}</span>` : '<span class="version-chip" style="background:#EFECE3;color:var(--muted)">尚未同步</span>'}
                ${app.previous_version ? `<span class="source-tag ghost" style="padding:0;color:var(--muted)">上一版 ${esc(formatVersion(app.previous_version))}</span>` : ''}
              </div>
            </div>
          </div>
          <p class="drawer-summary">${esc(app.summary)}</p>
          <p class="drawer-desc">${esc(app.description || '')}</p>
          <div class="drawer-actions">
            <button class="btn btn-dark btn-lg" type="button" data-action="install-guide" data-slug="${esc(app.slug)}">${icon('terminal')} 安装到本机</button>
            ${homepage}
          </div>
          <div class="info-grid">${infoCells}</div>

          <section class="drawer-section">
            <div class="drawer-sec-head"><h3>下载资源</h3><span>${resources.length} 个官方链接</span></div>
            <div class="dl-list">${dlRows}</div>
            <p class="fineprint">校验说明：SHA-256 摘要来自上游发布；标记「GPG 签名校验」的 Flathub 资源会在安装时由 Flatpak 校验仓库签名。所有链接均直接指向官方下载地址。</p>
          </section>

          <section class="drawer-section">
            <div class="drawer-sec-head"><h3>版本说明</h3>${releaseLink}</div>
            ${notesHtml}
            ${history}
          </section>
        </div>
      </aside>
    </div>`;
  }

  async function openDrawer(slug, triggerEl) {
    if (!slug) return;
    const returnFocus = (state.layer && state.layer.lastFocus) || triggerEl || document.activeElement;
    closeLayer({ restoreFocus: false });
    state.layer = { type: 'drawer', slug, lastFocus: returnFocus, data: null };
    document.documentElement.classList.add('no-scroll');
    byId('drawer-root').innerHTML = drawerShellHtml('', 'loading');
    const drawer = $('.drawer');
    if (drawer) drawer.focus({ preventScroll: true });
    let data;
    try {
      data = await api(`/api/apps/${encodeURIComponent(slug)}`);
    } catch (err) {
      if (!state.layer || state.layer.type !== 'drawer' || state.layer.slug !== slug) return;
      byId('drawer-root').innerHTML = drawerShellHtml(slug, 'error', err.message);
      const retry = $('.drawer [data-action="retry-drawer"]');
      if (retry) retry.focus({ preventScroll: true });
      return;
    }
    if (!state.layer || state.layer.type !== 'drawer' || state.layer.slug !== slug) return;
    state.layer.data = data;
    byId('drawer-root').innerHTML = drawerHtml(data);
    const newDrawer = $('.drawer');
    if (newDrawer) newDrawer.focus({ preventScroll: true });
  }

  function modalHtml({ slug, name }) {
    const origin = location.origin;
    const bootstrap = `curl -fsSL ${origin}/install.sh | bash`;
    const installCmd = slug ? `lumen install ${slug}` : 'lumen install obsidian';
    const title = slug ? `安装 ${name} 到本机` : '获取 Lumen 客户端';
    const step2Title = slug ? `安装 ${name}` : '安装任意应用（以 Obsidian 为例）';
    const step2Desc = slug
      ? '客户端从资源库获取最新版本，按当前发行版自动挑选 DEB、RPM、AppImage、Flatpak 或归档包，下载并校验后安装。'
      : '在终端执行安装命令，按提示确认即可；替换成任意应用标识可以安装其他软件。';
    const hint = slug
      ? `想先看安装包？<button class="link-btn" type="button" data-action="view-resources-for" data-slug="${esc(slug)}" data-name="${esc(name)}">浏览 ${esc(name)} 的下载资源</button>，或先用 <code>lumen install ${esc(slug)} --dry-run</code> 预览安装计划。`
      : `装好后运行 <code>lumen list</code> 浏览应用，或 <code>lumen search &lt;关键词&gt;</code> 快速查找。加上 <code>--dry-run</code> 可以先预览安装计划。`;
    const footnote = slug
      ? `客户端会自动选择适配本机架构的安装包；下载完成后先校验 SHA-256 或使用包管理器原生校验，再调用系统安装。`
      : `客户端是一个零依赖的 Python 3 单文件程序，会安装到 <code>~/.local/bin/lumen</code> 并记住当前服务地址。`;
    return `<div class="layer">
      <div class="overlay" data-action="close-layer"></div>
      <div class="modal" role="dialog" aria-modal="true" aria-labelledby="modal-title" tabindex="-1">
        <button class="icon-btn modal-close" type="button" data-action="close-layer" aria-label="关闭">${icon('x')}</button>
        <div class="modal-badge">${icon('terminal')}</div>
        <p class="eyebrow">Quick install</p>
        <h2 id="modal-title">${esc(title)}</h2>
        <p class="modal-sub">两条命令即可完成。客户端会从资源库读取最新下载地址，自动下载并校验，然后调用本机包管理器完成安装。</p>
        <ol class="steps">
          <li class="step">
            <div class="step-head"><span class="step-no">1</span><div class="step-copy"><span class="step-title">安装 Lumen 命令行客户端</span><span class="step-desc">只需执行一次，适用于任意主流 Linux 发行版</span></div></div>
            <div class="code-block"><code><span class="prompt">$</span>${esc(bootstrap)}</code><button class="copy-btn" type="button" data-action="copy-text" data-copy="${esc(bootstrap)}" data-label="复制">${icon('copy')}<span>复制</span></button></div>
          </li>
          <li class="step">
            <div class="step-head"><span class="step-no">2</span><div class="step-copy"><span class="step-title">${esc(step2Title)}</span><span class="step-desc">${esc(step2Desc)}</span></div></div>
            <div class="code-block"><code><span class="prompt">$</span>${esc(installCmd)}</code><button class="copy-btn" type="button" data-action="copy-text" data-copy="${esc(installCmd)}" data-label="复制">${icon('copy')}<span>复制</span></button></div>
          </li>
        </ol>
        <p class="modal-hint">${hint}</p>
        <p class="modal-footnote"><span class="dot-live"></span><span>${footnote}</span></p>
      </div>
    </div>`;
  }

  function openInstallGuide(slug = '') {
    const cleanSlug = String(slug || '').trim();
    const drawerApp = state.layer && state.layer.type === 'drawer' && state.layer.data ? state.layer.data.app : null;
    const name = cleanSlug ? ((drawerApp && drawerApp.slug === cleanSlug && drawerApp.name) || findAppName(cleanSlug)) : '';
    const returnFocus = (state.layer && state.layer.lastFocus) || document.activeElement;
    closeLayer({ restoreFocus: false });
    state.layer = { type: 'modal', slug: cleanSlug, name, lastFocus: returnFocus };
    document.documentElement.classList.add('no-scroll');
    byId('modal-root').innerHTML = modalHtml({ slug: cleanSlug, name });
    const modal = $('.modal');
    if (modal) modal.focus({ preventScroll: true });
  }

  function viewResourcesFor(slug, name) {
    const query = name || findAppName(slug);
    closeLayer({ restoreFocus: false });
    const r = state.resources;
    r.filters = { q: query, source: '', kind: '', arch: '', sort: 'recent', page: 1 };
    if (state.route === 'resources') {
      loadResources({ skeleton: false });
      window.scrollTo({ top: 0, behavior: 'smooth' });
    } else {
      location.hash = '#/resources';
    }
  }

  // ───────────────────────────── actions ─────────────────────────────
  async function handleCopyButton(button, text, toastMessage) {
    const ok = await copyText(text || '');
    if (!ok) { showToast('复制失败，请手动选择文本复制', 'error'); return; }
    if (button && button.classList.contains('copy-btn')) {
      button.classList.add('copied');
      button.innerHTML = `${icon('check')}<span>已复制</span>`;
      window.clearTimeout(button._copyTimer);
      button._copyTimer = window.setTimeout(() => {
        button.classList.remove('copied');
        const label = button.dataset.label || '复制';
        button.innerHTML = `${icon('copy')}<span>${esc(label)}</span>`;
      }, 1800);
    }
    if (toastMessage) showToast(toastMessage, 'ok');
  }

  function applySourceFilter(source) {
    const toggleOff = state.route === 'explore' && state.source === source;
    state.source = toggleOff ? '全部' : source;
    state.category = '全部';
    state.query = '';
    const search = byId('global-search');
    if (search) search.value = '';
    if (state.route !== 'explore') {
      location.hash = '#/explore';
      return;
    }
    updateChrome();
    loadExplore({ skeleton: false });
  }

  async function dispatchAction(action, el, event) {
    switch (action) {
      case 'open-app':
        await openDrawer(el.dataset.slug, el);
        break;
      case 'install-guide':
        openInstallGuide(el.dataset.slug || '');
        break;
      case 'install-app':
        await installApp();
        break;
      case 'close-layer':
        closeLayer();
        break;
      case 'copy-text':
        await handleCopyButton(el, el.dataset.copy || '', '已复制到剪贴板');
        break;
      case 'copy-link':
        await handleCopyButton(null, el.dataset.copy || '', '下载链接已复制');
        break;
      case 'copy-install': {
        const cmd = `lumen install ${el.dataset.slug || ''}`.trim();
        await handleCopyButton(null, cmd, `安装命令已复制：${cmd}`);
        break;
      }
      case 'copy-api':
        await handleCopyButton(null, `${location.origin}/api/resources`, '资源 API 地址已复制');
        break;
      case 'sync':
        await triggerSync();
        break;
      case 'filter-source':
        applySourceFilter(el.dataset.source || '');
        break;
      case 'set-source':
        state.source = el.dataset.source === 'all' ? '全部' : (el.dataset.source || '全部');
        updateChrome();
        await loadExplore({ skeleton: false });
        break;
      case 'set-category':
        state.category = el.dataset.category || '全部';
        await loadExplore({ skeleton: false });
        break;
      case 'clear-filters':
        clearExploreFilters();
        break;
      case 'hero-prev':
        rotateHero(-1);
        break;
      case 'hero-next':
        rotateHero(1);
        break;
      case 'hero-to':
        rotateHero(0, Number(el.dataset.index) || 0);
        break;
      case 'load-more-updates':
        await loadMoreUpdates(el);
        break;
      case 'clear-res-filters':
        clearResourceFilters();
        break;
      case 'res-page':
        jumpToResourcesPage(Number(el.dataset.page) || 1);
        break;
      case 'web-search': {
        const input = byId('global-search');
        await openWebSearch(input ? input.value : state.query);
        break;
      }
      case 'ws-resolve':
        await wsResolve(Number(el.dataset.id) || 0, { candidate_index: Number(el.dataset.index) || 0 });
        break;
      case 'ws-resolve-url': {
        const id = Number(el.dataset.id) || 0;
        const input = byId('ws-url-input');
        const url = input ? input.value.trim() : '';
        if (!url) { showToast('请先粘贴 GitHub 仓库、Flathub 页面或安装包直链', 'error'); if (input) input.focus(); break; }
        await wsResolve(id, { url });
        break;
      }
      case 'ws-retry':
        await wsRetry(Number(el.dataset.id) || 0);
        break;
      case 'ws-open-app':
        closeLayer({ restoreFocus: false });
        await openDrawer(el.dataset.slug || '', el);
        break;
      case 'retry-route':
        await loadRoute({ skeleton: true });
        break;
      case 'retry-drawer':
        await openDrawer(el.dataset.slug || '', el);
        break;
      case 'view-resources-for':
        viewResourcesFor(el.dataset.slug || '', el.dataset.name || '');
        break;
      default:
        break;
    }
  }

  // ───────────────────────────── events ─────────────────────────────
  let globalSearchTimer = null;
  let resSearchTimer = null;

  // ───────────────────────────── PWA install ─────────────────────────────
  function isStandalone() {
    return (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || window.navigator.standalone === true;
  }

  function updateInstallButton() {
    const btn = byId('install-app-btn');
    if (!btn) return;
    btn.hidden = !state.pwa.prompt || isStandalone();
  }

  async function installApp() {
    const prompt = state.pwa.prompt;
    if (!prompt) {
      showToast('当前浏览器未提供一键安装：可用 Chrome / Edge 地址栏右侧的安装图标，或运行 lumen app --install-launcher', 'info');
      return;
    }
    state.pwa.prompt = null;
    updateInstallButton();
    try {
      prompt.prompt();
      const choice = await prompt.userChoice;
      if (choice && choice.outcome === 'accepted') showToast('已安装 Lumen 桌面应用，之后从应用菜单直接打开', 'ok');
    } catch (err) {
      // The prompt can only be shown once; ignore stale events.
    }
  }

  function setupPwa() {
    window.addEventListener('beforeinstallprompt', (event) => {
      event.preventDefault();
      state.pwa.prompt = event;
      updateInstallButton();
    });
    window.addEventListener('appinstalled', () => {
      state.pwa.prompt = null;
      state.pwa.installed = true;
      updateInstallButton();
      showToast('已安装 Lumen 桌面应用，之后不用再记域名', 'ok');
    });
    updateInstallButton();
    if ('serviceWorker' in navigator) {
      const register = () => navigator.serviceWorker.register('/sw.js').catch(() => {});
      if (document.readyState === 'complete') register();
      else window.addEventListener('load', register);
    }
  }

  function bindEvents() {
    // Click delegation
    document.addEventListener('click', (event) => {
      const el = event.target.closest('[data-action]');
      if (!el) return;
      const action = el.dataset.action;
      // Let disabled buttons do nothing.
      if ((el.tagName === 'BUTTON' || el.tagName === 'A') && el.hasAttribute('disabled')) return;
      // Don't hijack modifier-clicks on links.
      if (el.tagName === 'A' && (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)) return;
      event.preventDefault();
      dispatchAction(action, el, event);
    });

    document.addEventListener('change', (event) => {
      const id = event.target.id;
      if (id === 'explore-sort') {
        state.sort = event.target.value;
        loadExplore({ skeleton: false });
      } else if (id === 'res-source') {
        state.resources.filters.source = event.target.value; state.resources.filters.page = 1;
        loadResources({ skeleton: false });
      } else if (id === 'res-kind') {
        state.resources.filters.kind = event.target.value; state.resources.filters.page = 1;
        loadResources({ skeleton: false });
      } else if (id === 'res-arch') {
        state.resources.filters.arch = event.target.value; state.resources.filters.page = 1;
        loadResources({ skeleton: false });
      } else if (id === 'res-sort') {
        state.resources.filters.sort = event.target.value; state.resources.filters.page = 1;
        loadResources({ skeleton: false });
      }
    });

    // Search inputs
    document.addEventListener('input', (event) => {
      const target = event.target;
      if (target.id === 'global-search') {
        state.query = target.value;
        window.clearTimeout(globalSearchTimer);
        if (state.route !== 'explore') {
          if (state.route !== 'explore') {
            state.category = '全部';
            state.source = '全部';
          }
          location.hash = '#/explore';
          return;
        }
        globalSearchTimer = window.setTimeout(() => {
          if (state.route === 'explore') loadExplore({ skeleton: false });
        }, 200);
      } else if (target.id === 'res-search') {
        state.resources.filters.q = target.value;
        state.resources.filters.page = 1;
        window.clearTimeout(resSearchTimer);
        resSearchTimer = window.setTimeout(() => {
          if (state.route === 'resources') loadResources({ skeleton: false, restoreFocus: true });
        }, 220);
      }
    });

    // Keyboard shortcuts + layer focus trap + card activation
    document.addEventListener('keydown', (event) => {
      const target = event.target;
      const isEditable = target && (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA' || target.tagName === 'SELECT' || target.isContentEditable);

      if (event.key === 'Escape' && state.layer) {
        event.preventDefault();
        closeLayer();
        return;
      }

      if (event.key === 'Tab' && state.layer) {
        const root = state.layer.type === 'drawer' ? byId('drawer-root') : byId('modal-root');
        const container = root ? root.firstElementChild : null;
        if (!container) return;
        const focusables = $$('button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])', root)
          .filter((node) => node.offsetParent !== null || node === document.activeElement);
        if (!focusables.length) { event.preventDefault(); if (container.focus) container.focus(); return; }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;
        const layerRoot = state.layer.type === 'drawer' ? $('.drawer', root) : $('.modal', root);
        if (!layerRoot || active === layerRoot || !layerRoot.contains(active)) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        } else if (event.shiftKey && active === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && active === last) {
          event.preventDefault();
          first.focus();
        }
        return;
      }

      if (!isEditable && !event.metaKey && !event.ctrlKey && !event.altKey) {
        if (event.key === '/') {
          event.preventDefault();
          const search = byId('global-search');
          if (search) { search.focus(); search.select(); }
          return;
        }
        if ((event.key === 'Enter' || event.key === ' ') && target && target.matches && target.matches('[role="button"][data-action]')) {
          event.preventDefault();
          target.click();
          return;
        }
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        const search = byId('global-search');
        if (search) { search.focus(); search.select(); }
      }
    });

    // Close layer when clicking the dim overlay directly (delegation already covers data-action)
    window.addEventListener('hashchange', handleRouteChange);
  }

  // ───────────────────────────── boot ─────────────────────────────
  async function boot() {
    setupPwa();
    bindEvents();
    if (!location.hash) history.replaceState(null, '', '#/explore');
    state.route = currentRoute();
    updateChrome();
    await refreshStatus();
    await loadRoute({ skeleton: true });
    window.setInterval(refreshStatus, 4000);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
