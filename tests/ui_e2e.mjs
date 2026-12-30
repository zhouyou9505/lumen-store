#!/usr/bin/env node
/**
 * Lumen Store — browser end-to-end check.
 *
 * Drives headless Chrome over the DevTools protocol (no npm dependencies).
 * Usage:  node tests/ui_e2e.mjs [--url http://127.0.0.1:8787] [--screens docs/screens]
 */
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import process from 'node:process';

const args = process.argv.slice(2);
function argValue(flag, fallback) {
  const i = args.indexOf(flag);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
}
const BASE_URL = argValue('--url', process.env.LUMEN_URL || 'http://127.0.0.1:8787').replace(/\/+$/, '');
const SCREENS_DIR = argValue('--screens', '');
const CHROME = process.env.CHROME || 'google-chrome';
const DEBUG_PORT = Number(process.env.CDP_PORT || 9333);
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const checks = [];
function check(name, ok, detail = '') {
  checks.push({ name, ok: Boolean(ok), detail: String(detail || '') });
  console.log(`${ok ? '  ✓' : '  ✗'} ${name}${!ok && detail ? `  — ${detail}` : ''}`);
}

async function waitFor(fn, timeout = 9000, interval = 120) {
  const started = Date.now();
  let lastError = null;
  while (Date.now() - started < timeout) {
    try {
      const value = await fn();
      if (value) return value;
    } catch (err) { lastError = err; }
    await delay(interval);
  }
  throw lastError || new Error('waitFor timed out');
}

const profileDir = mkdtempSync(path.join(tmpdir(), 'lumen-chrome-'));
const chrome = spawn(CHROME, [
  '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
  '--disable-extensions', '--disable-background-networking', '--no-first-run',
  '--disable-features=Translate,MediaRouter', '--mute-audio',
  `--remote-debugging-port=${DEBUG_PORT}`, `--user-data-dir=${profileDir}`,
  '--window-size=1440,1000', 'about:blank',
], { stdio: ['ignore', 'ignore', 'ignore'] });

let ws = null;
let nextId = 1;
const pending = new Map();
const pageErrors = [];
const failedRequests = [];
let sessionReady = false;

function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evalJs(expression) {
  const res = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (res.exceptionDetails) {
    throw new Error(res.exceptionDetails.exception?.description || res.exceptionDetails.text || 'evaluate failed');
  }
  return res.result?.value;
}

async function shot(name, { full = false } = {}) {
  if (!SCREENS_DIR) return;
  mkdirSync(SCREENS_DIR, { recursive: true });
  const params = { format: 'png', captureBeyondViewport: full, fromSurface: true };
  if (full) {
    const metrics = await send('Page.getLayoutMetrics');
    const size = metrics.cssContentSize || metrics.contentSize;
    params.clip = { x: 0, y: 0, width: size.width, height: size.height, scale: 1 };
  }
  const res = await send('Page.captureScreenshot', params);
  writeFileSync(path.join(SCREENS_DIR, name), Buffer.from(res.data, 'base64'));
}

async function goto(hash, waitSelector) {
  await send('Page.navigate', { url: `${BASE_URL}/${hash}` });
  await waitFor(async () => (await evalJs('document.readyState')) === 'complete');
  if (waitSelector) {
    await waitFor(async () => await evalJs(`!!document.querySelector(${JSON.stringify(waitSelector)})`), 12000);
  }
  await delay(350);
}

async function pressEscape() {
  await send('Input.dispatchKeyEvent', { type: 'keyDown', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27, nativeVirtualKeyCode: 27 });
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: 'Escape', code: 'Escape', windowsVirtualKeyCode: 27, nativeVirtualKeyCode: 27 });
  await delay(250);
}

async function main() {
  console.log(`\nLumen UI E2E — ${BASE_URL}\n`);
  // 目录会随全网搜索导入而增长：期望数量从服务端实时读取，而不是写死。
  const liveStatus = await (await fetch(`${BASE_URL}/api/status`)).json();
  const EXPECT_APPS = Number(liveStatus?.counts?.apps) || 53;
  const devFacet = await (await fetch(`${BASE_URL}/api/apps?limit=100&category=${encodeURIComponent('开发工具')}`)).json();
  const EXPECT_DEV = Number(devFacet?.total) || 0;
  const EXPECT_DEV_GH = (devFacet?.items || []).filter((a) => a.source === 'github').length;
  console.log(`期望应用数 ${EXPECT_APPS}（开发工具 ${EXPECT_DEV}，其中 GitHub ${EXPECT_DEV_GH}）`);
  const version = await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/version`).catch(() => null);
    return res && res.ok ? res.json() : null;
  }, 10000);
  const target = await (await fetch(`http://127.0.0.1:${DEBUG_PORT}/json/new?about:blank`, { method: 'PUT' })).json();
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message)); else resolve(msg.result);
      return;
    }
    if (!sessionReady) return;
    if (msg.method === 'Runtime.exceptionThrown') {
      const detail = msg.params.exceptionDetails;
      pageErrors.push(detail.exception?.description || detail.text || 'Uncaught exception');
    } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      pageErrors.push(msg.params.args.map((a) => a.value ?? a.description ?? '').join(' '));
    } else if (msg.method === 'Log.entryAdded' && msg.params.entry.level === 'error') {
      pageErrors.push(`${msg.params.entry.text} (${msg.params.entry.url || ''})`);
    } else if (msg.method === 'Network.loadingFailed' && !msg.params.canceled) {
      failedRequests.push(`${msg.params.errorText} ${msg.params.type}`);
    }
  };

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Log.enable');
  await send('Network.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  sessionReady = true;
  console.log('Chrome', version.Browser);

  // ── 1. Explore
  await goto('#/explore', '.hero');
  const explore = await evalJs(`(() => {
    const cards = [...document.querySelectorAll('.app-card')];
    return {
      title: document.title,
      heroTitle: document.querySelector('.hero-title')?.textContent,
      heroSummary: document.querySelector('.hero-summary')?.textContent,
      cards: cards.length,
      firstCard: cards[0]?.querySelector('h3')?.textContent,
      chips: document.querySelectorAll('.chip').length,
      metrics: [...document.querySelectorAll('.metric-num')].map(e => e.textContent.trim()),
      freshness: document.querySelector('#freshness-text')?.textContent,
      brokenImages: [...document.images].filter(img => img.complete && img.naturalWidth === 0).map(img => img.src),
      overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
      sidebarActive: document.querySelector('.nav-item.active')?.dataset.nav,
      manifestHref: document.querySelector('link[rel="manifest"]')?.getAttribute('href') || '',
      hasInstallBtn: Boolean(document.querySelector('#install-app-btn')),
      themeColor: document.querySelector('meta[name="theme-color"]')?.getAttribute('content') || '',
    };
  })()`);
  check('探索页标题正确', explore.title.includes('Lumen'), explore.title);
  check('Hero 展示精选应用', !!explore.heroTitle && !!explore.heroSummary, `${explore.heroTitle} / ${explore.heroSummary}`);
  check(`应用卡片数量为 ${EXPECT_APPS}`, explore.cards === EXPECT_APPS, `cards=${explore.cards}`);
  check('分类筛选 chips 渲染', explore.chips >= 10, `chips=${explore.chips}`);
  check('探索页无横向溢出', !explore.overflow);
  check('探索页无破图', explore.brokenImages.length === 0, explore.brokenImages.join(', '));
  check('侧边栏高亮探索', explore.sidebarActive === 'explore', String(explore.sidebarActive));
  check('页面声明 PWA manifest 与安装按钮', explore.manifestHref === '/manifest.webmanifest' && explore.hasInstallBtn === true, `${explore.manifestHref} btn=${explore.hasInstallBtn}`);
  const swReady = await waitFor(async () => evalJs(`(async () => {
    if (!('serviceWorker' in navigator)) return 'no-sw';
    const reg = await Promise.race([
      navigator.serviceWorker.ready,
      new Promise((resolve) => setTimeout(() => resolve(null), 4000)),
    ]);
    if (!reg) return 'timeout';
    const res = await fetch('/manifest.webmanifest');
    const manifest = await res.json();
    return (reg.active || reg.installing || reg.waiting) && manifest.short_name === 'Lumen' ? 'ok' : 'bad';
  })()`), 8000).catch(() => 'error');
  check('Service Worker 已注册且 manifest 可读取', swReady === 'ok', swReady);
  await shot('explore.png');
  await shot('explore-full.png', { full: true });

  // filter by category chip (开发工具)
  await evalJs(`[...document.querySelectorAll('.chip')].find(c => c.dataset.category === '开发工具')?.click()`);
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.app-card').length`)) === EXPECT_DEV);
  const devCount = await evalJs(`document.querySelectorAll('.app-card').length`);
  check(`分类筛选：开发工具 ${EXPECT_DEV} 款`, devCount === EXPECT_DEV, `cards=${devCount}`);
  // source toggle within explore
  await evalJs(`[...document.querySelectorAll('.seg button')].find(b => b.dataset.source === 'github')?.click()`);
  await waitFor(async () => (await evalJs(`document.querySelector('.result-line')?.textContent || ''`)).includes('GitHub Releases'));
  const devGithub = await evalJs(`document.querySelectorAll('.app-card').length`);
  check(`分类 + 来源组合筛选生效（开发工具 × GitHub = ${EXPECT_DEV_GH}）`, devGithub === EXPECT_DEV_GH, `cards=${devGithub}`);
  // clear filters
  await evalJs(`document.querySelector('[data-action="clear-filters"]')?.click()`);
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.app-card').length`)) === EXPECT_APPS);

  // search input
  await evalJs(`(() => { const i = document.querySelector('#global-search'); i.value = 'firefox'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.app-card').length`)) === 1, 5000);
  const searchHit = await evalJs(`document.querySelector('.app-card h3')?.textContent`);
  check('全局搜索 firefox 命中 1 个应用', searchHit === 'Firefox', String(searchHit));
  await evalJs(`(() => { const i = document.querySelector('#global-search'); i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.app-card').length`)) === EXPECT_APPS);

  // hero next
  const heroBefore = await evalJs(`document.querySelector('.hero-title')?.textContent`);
  await evalJs(`document.querySelector('[data-action="hero-next"]')?.click()`);
  await delay(300);
  const heroAfter = await evalJs(`document.querySelector('.hero-title')?.textContent`);
  check('Hero 轮播切换生效', heroBefore !== heroAfter, `${heroBefore} → ${heroAfter}`);
  await evalJs(`document.querySelector('[data-action="hero-prev"]')?.click()`);
  await delay(200);

  // ── 2. Drawer
  await evalJs(`document.querySelector('.app-card')?.click()`);
  await waitFor(async () => await evalJs(`!!document.querySelector('#drawer-title')`));
  await delay(450);
  const drawer = await evalJs(`(() => ({
    title: document.querySelector('#drawer-title')?.textContent,
    rows: document.querySelectorAll('.drawer .dl-row').length,
    actions: [...document.querySelectorAll('.drawer .drawer-actions .btn')].map(b => b.textContent.trim()),
    info: [...document.querySelectorAll('.drawer .info-cell')].map(c => c.textContent.trim()),
    notes: document.querySelector('.drawer .release-notes, .drawer .empty-note')?.textContent.length || 0,
    locked: document.documentElement.classList.contains('no-scroll'),
  }))()`);
  check('应用详情抽屉打开', !!drawer.title, String(drawer.title));
  check('抽屉列出来源下载资源', drawer.rows >= 1, `rows=${drawer.rows}`);
  check('抽屉包含安装与官网操作', drawer.actions.length >= 1 && drawer.actions[0].includes('安装'), drawer.actions.join(' | '));
  check('抽屉打开时锁定页面滚动', drawer.locked);
  await shot('drawer.png');

  // release notes scroll area present?
  const hasNotes = await evalJs(`!!document.querySelector('.drawer .release-notes')`);
  check('版本说明区域已渲染', hasNotes || drawer.notes > 0);

  // open install guide from drawer
  await evalJs(`document.querySelector('.drawer [data-action="install-guide"]')?.click()`);
  await waitFor(async () => await evalJs(`!!document.querySelector('.modal')`));
  await delay(350);
  const modal = await evalJs(`(() => ({
    title: document.querySelector('#modal-title')?.textContent,
    codes: [...document.querySelectorAll('.modal .code-block code')].map(c => c.textContent.trim()),
    copyButtons: document.querySelectorAll('.modal .copy-btn').length,
    drawerGone: !document.querySelector('.drawer'),
  }))()`);
  check('安装引导弹窗打开并替换抽屉', modal.drawerGone && modal.title.includes('安装'), modal.title);
  check('安装引导包含客户端安装命令', modal.codes.some((c) => c.includes('install.sh')), modal.codes[0]);
  check('安装引导包含应用安装命令', modal.codes.some((c) => c.includes('lumen install')), modal.codes[1]);
  check('复制按钮已渲染', modal.copyButtons === 2, `buttons=${modal.copyButtons}`);
  await shot('install-modal.png');
  await pressEscape();
  const afterEscape = await evalJs(`({ modal: !!document.querySelector('.modal'), drawer: !!document.querySelector('.drawer'), locked: document.documentElement.classList.contains('no-scroll') })`);
  check('Esc 关闭弹窗并恢复滚动', !afterEscape.modal && !afterEscape.drawer && !afterEscape.locked, JSON.stringify(afterEscape));

  // open drawer again and close with overlay
  await evalJs(`document.querySelector('.app-card')?.click()`);
  await waitFor(async () => await evalJs(`!!document.querySelector('#drawer-title')`));
  await evalJs(`document.querySelector('.overlay')?.click()`);
  await delay(250);
  check('点击遮罩关闭抽屉', !(await evalJs(`!!document.querySelector('.drawer')`)));

  // ── 3. Resources
  await goto('#/resources', '.res-table tbody tr');
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.res-table tbody tr').length`)) === 12);
  const resources = await evalJs(`(() => ({
    rows: document.querySelectorAll('.res-table tbody tr').length,
    stats: [...document.querySelectorAll('.stat-num')].map(e => e.textContent.trim()),
    countPill: document.querySelector('.resources-panel .count-pill')?.textContent,
    pager: document.querySelector('.pager-info')?.textContent,
    activeNav: document.querySelector('.nav-item.active')?.dataset.nav,
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
    kindBadges: document.querySelectorAll('.res-table tbody .kind-badge').length,
    verifyBadges: document.querySelectorAll('.res-table tbody .verify').length,
  }))()`);
  check('资源管理器表格首屏 12 行', resources.rows === 12, `rows=${resources.rows}`);
  check('资源统计卡片渲染 4 项', resources.stats.length === 4, resources.stats.join(' | '));
  check('资源分页信息正确', /1 \/ \d+/.test(resources.pager || ''), resources.pager);
  check('资源页无横向溢出', !resources.overflow);
  check('资源行包含格式与校验标记', resources.kindBadges === 12 && resources.verifyBadges === 12, `${resources.kindBadges}/${resources.verifyBadges}`);
  await shot('resources.png');
  await shot('resources-full.png', { full: true });

  // next page
  await evalJs(`document.querySelector('[data-action="res-page"][data-page="2"]')?.click()`);
  await waitFor(async () => (await evalJs(`document.querySelector('.pager-info')?.textContent`))?.startsWith('2 /'));
  check('资源下一页翻页生效', true);

  // kind filter
  await evalJs(`(() => { const s = document.querySelector('#res-kind'); s.value = 'flatpak'; s.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`);
  await waitFor(async () => {
    const info = await evalJs(`document.querySelector('.pager-info')?.textContent || ''`);
    return info.startsWith('1 /') && (await evalJs(`document.querySelectorAll('.res-table tbody tr').length`)) === 12;
  });
  const flatpakOnly = await evalJs(`[...document.querySelectorAll('.res-table tbody tr .kind-badge')].every(b => b.textContent === 'Flatpak')`);
  check('按格式筛选：仅显示 Flatpak', flatpakOnly);
  await evalJs(`document.querySelector('[data-action="clear-res-filters"]')?.click()`);
  await waitFor(async () => (await evalJs(`document.querySelector('.pager-info')?.textContent`))?.startsWith('1 /'));

  // resource search
  await evalJs(`(() => { const i = document.querySelector('#res-search'); i.value = 'firefox'; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.res-table tbody tr').length`)) === 1, 5000);
  const resSearch = await evalJs(`(() => ({ text: document.querySelector('.res-table tbody tr')?.textContent || '', focused: document.activeElement?.id }))()`);
  check('资源搜索 firefox 命中 1 行', resSearch.text.includes('Firefox') && resSearch.text.includes('flatpakref'), resSearch.text.slice(0, 60));
  check('资源搜索后焦点保留在输入框', resSearch.focused === 'res-search', String(resSearch.focused));
  await evalJs(`document.querySelector('[data-action="clear-res-filters"]')?.click()`);
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.res-table tbody tr').length`)) === 12);

  // ── 4. Updates
  await goto('#/updates', '.update-row');
  const updates = await evalJs(`(() => ({
    rows: document.querySelectorAll('.update-row').length,
    week: document.querySelector('.week-num')?.textContent,
    dateCell: document.querySelector('.update-date')?.textContent.trim(),
    title: document.title,
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
  }))()`);
  check('最近更新首屏 8 条', updates.rows === 8, `rows=${updates.rows}`);
  check('最近更新页无横向溢出', !updates.overflow);
  await shot('updates.png');
  await shot('updates-full.png', { full: true });
  const moreBtn = await evalJs(`!!document.querySelector('[data-action="load-more-updates"]')`);
  if (moreBtn) {
    await evalJs(`document.querySelector('[data-action="load-more-updates"]')?.click()`);
    await waitFor(async () => (await evalJs(`document.querySelectorAll('.update-row').length`)) >= 16, 6000);
    const moreRows = await evalJs(`document.querySelectorAll('.update-row').length`);
    check('最近更新加载更多生效', moreRows >= 16, `rows=${moreRows}`);
  } else {
    check('最近更新加载更多按钮存在', false, 'button missing');
  }

  // open detail from update row title
  await evalJs(`document.querySelector('.update-name')?.click()`);
  await waitFor(async () => await evalJs(`!!document.querySelector('#drawer-title')`));
  check('从更新列表可打开应用详情', true);
  await pressEscape();

  // ── 5. 全网搜索（搜索框右侧按钮 → 结果弹窗）
  await goto('#/explore', '.hero');
  const wsEntry = await evalJs(`(() => {
    const box = document.querySelector('.search-box');
    const btn = document.querySelector('#websearch-btn');
    const input = document.querySelector('#global-search');
    return {
      exists: !!btn,
      inSearchBox: !!btn && box.contains(btn),
      hasWishNav: !!document.querySelector('.nav-item[data-nav="wishes"]'),
      label: btn?.textContent?.trim() || '',
      rightOfInput: !!btn && !!input && btn.getBoundingClientRect().left > input.getBoundingClientRect().left,
    };
  })()`);
  check('搜索框右侧有「全网搜索」按钮', wsEntry.exists && wsEntry.inSearchBox && wsEntry.label.includes('全网搜索') && wsEntry.rightOfInput, JSON.stringify(wsEntry));
  check('侧边栏不再有许愿池入口', !wsEntry.hasWishNav);
  // 空关键词：只提示并聚焦输入框，不打开弹窗
  await evalJs(`document.querySelector('#websearch-btn')?.click()`);
  await delay(300);
  const wsEmpty = await evalJs(`({ modal: !!document.querySelector('.ws-modal'), focused: document.activeElement?.id || '' })`);
  check('空关键词点击只提示并聚焦搜索框', !wsEmpty.modal && wsEmpty.focused === 'global-search', JSON.stringify(wsEmpty));
  // 输入已收录软件：本地目录直接命中，无需外网
  await evalJs(`(() => { const i = document.querySelector('#global-search'); i.value = '微信'; i.dispatchEvent(new Event('input', { bubbles: true })); document.querySelector('#websearch-btn').click(); return true; })()`);
  await waitFor(async () => (await evalJs(`document.querySelector('.ws-result')?.textContent || ''`)).includes('lumen install wechat'), 8000);
  const wsDone = await evalJs(`(() => ({
    modal: !!document.querySelector('.ws-modal'),
    title: document.querySelector('#ws-title')?.textContent || '',
    status: document.querySelector('.ws-status')?.textContent || '',
    result: document.querySelector('.ws-result')?.textContent || '',
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
  }))()`);
  check('弹窗展示搜索标题、状态与收录结果', wsDone.modal && wsDone.title.includes('微信') && wsDone.status === '平台已收录' && wsDone.result.includes('lumen install wechat'), JSON.stringify(wsDone));
  check('全网搜索弹窗无横向溢出', !wsDone.overflow);
  await shot('websearch.png');
  await pressEscape();
  await waitFor(async () => !(await evalJs(`!!document.querySelector('.ws-modal')`)), 4000);
  check('Esc 可关闭全网搜索弹窗', true);
  // 清空搜索框，恢复完整目录（后面的移动端检查需要未筛选的列表）
  await evalJs(`(() => { const i = document.querySelector('#global-search'); i.value = ''; i.dispatchEvent(new Event('input', { bubbles: true })); return true; })()`);
  await waitFor(async () => (await evalJs(`document.querySelectorAll('.app-card').length`)) === EXPECT_APPS, 8000);

  // ── 6. Activity
  await goto('#/activity', '.sync-item');
  const activity = await evalJs(`(() => ({
    runs: document.querySelectorAll('.sync-item').length,
    engine: [...document.querySelectorAll('.engine-card .sys-row')].length,
    installs: document.querySelectorAll('.install-item').length,
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
  }))()`);
  check('同步动态至少 1 条记录', activity.runs >= 1, `runs=${activity.runs}`);
  check('同步引擎状态卡渲染', activity.engine >= 4, `rows=${activity.engine}`);
  check('动态页无横向溢出', !activity.overflow);
  await shot('activity.png');
  await shot('activity-full.png', { full: true });

  // ── 6. Mobile viewport
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await goto('#/explore', '.hero');
  const mobileExplore = await evalJs(`(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
    bottomNav: getComputedStyle(document.querySelector('.sidebar')).position,
    cards: document.querySelectorAll('.app-card').length,
    heroTitle: document.querySelector('.hero-title')?.textContent,
  }))()`);
  check('移动端探索页无横向溢出', mobileExplore.scrollWidth <= mobileExplore.innerWidth + 1, `scrollWidth=${mobileExplore.scrollWidth}`);
  check('移动端底部导航为 fixed', mobileExplore.bottomNav === 'fixed', mobileExplore.bottomNav);
  check('移动端卡片完整渲染', mobileExplore.cards === EXPECT_APPS, `cards=${mobileExplore.cards}`);
  await shot('mobile-explore.png');

  const mobileSearch = await evalJs(`(() => {
    const btn = document.querySelector('#websearch-btn');
    const r = btn ? btn.getBoundingClientRect() : null;
    return { exists: !!btn, scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth, right: r ? Math.round(r.right) : 0, width: r ? Math.round(r.width) : 0 };
  })()`);
  check('移动端搜索框保留全网搜索按钮且不溢出', mobileSearch.exists && mobileSearch.width > 0 && mobileSearch.right <= mobileSearch.innerWidth + 1 && mobileSearch.scrollWidth <= mobileSearch.innerWidth + 1, JSON.stringify(mobileSearch));

  await evalJs(`location.hash = '#/resources'`);
  await waitFor(async () => await evalJs(`document.querySelectorAll('.res-table tbody tr').length === 12`), 7000);
  await delay(300);
  const mobileResources = await evalJs(`({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth })`);
  check('移动端资源页页面本身无横向溢出（表格内部滚动）', mobileResources.scrollWidth <= mobileResources.innerWidth + 1, `scrollWidth=${mobileResources.scrollWidth}`);
  await shot('mobile-resources.png');

  // mobile card -> drawer
  await evalJs(`location.hash = '#/explore'`);
  await waitFor(async () => await evalJs(`!!document.querySelector('.app-card')`), 7000);
  await delay(300);
  await evalJs(`document.querySelector('.app-card')?.click()`);
  await waitFor(async () => await evalJs(`!!document.querySelector('#drawer-title')`), 6000);
  await delay(450);
  const mobileDrawer = await evalJs(`(() => { const d = document.querySelector('.drawer'); const r = d.getBoundingClientRect(); return { width: Math.round(r.width), innerWidth: window.innerWidth, top: Math.round(r.top) }; })()`);
  check('移动端详情抽屉占满宽度', mobileDrawer.width === mobileDrawer.innerWidth, JSON.stringify(mobileDrawer));
  await shot('mobile-drawer.png');

  // ── console / network health
  const realErrors = pageErrors.filter((e) => e && !/favicon/.test(e));
  check('浏览器控制台无报错', realErrors.length === 0, realErrors.slice(0, 3).join(' || '));
  check('无失败的网络请求', failedRequests.length === 0, failedRequests.slice(0, 3).join(' || '));

  const failed = checks.filter((c) => !c.ok);
  console.log(`\n${failed.length ? '✗ FAILED' : '✓ PASSED'} — ${checks.length - failed.length}/${checks.length} checks passed\n`);
  if (failed.length) {
    for (const f of failed) console.log(`  - ${f.name}: ${f.detail}`);
  }
  await send('Browser.close').catch(() => {});
  ws.close();
  chrome.kill('SIGKILL');
  await delay(300);
  try { rmSync(profileDir, { recursive: true, force: true }); } catch (e) { /* ignore */ }
  process.exit(failed.length ? 1 : 0);
}

main().catch(async (err) => {
  console.error('\nE2E crashed:', err);
  if (pageErrors.length) console.error('Page errors:', pageErrors.slice(0, 6));
  if (failedRequests.length) console.error('Failed requests:', failedRequests.slice(0, 6));
  try { if (ws) { await send('Browser.close'); ws.close(); } } catch (e) { /* ignore */ }
  chrome.kill('SIGKILL');
  try { rmSync(profileDir, { recursive: true, force: true }); } catch (e) { /* ignore */ }
  process.exit(1);
});
