#!/usr/bin/env node
/**
 * Minimal headless-Chrome renderer (no npm dependencies, drives CDP over WebSocket).
 *
 * Usage:
 *   node scripts/render.mjs --url <url-or-file> --out <file.png> [--width 1440] [--height 1000]
 *                           [--full] [--scale 1] [--wait 600] [--selector "#main"]
 */
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import process from 'node:process';
import { pathToFileURL } from 'node:url';

const args = process.argv.slice(2);
const flag = (name, fallback = '') => {
  const i = args.indexOf(`--${name}`);
  return i >= 0 && args[i + 1] ? args[i + 1] : fallback;
};
const has = (name) => args.includes(`--${name}`);
const delay = (ms) => new Promise((r) => setTimeout(r, ms));

let url = flag('url');
const out = flag('out');
if (!url || !out) {
  console.error('usage: node scripts/render.mjs --url <url|file> --out <png> [--width N] [--height N] [--full] [--scale N] [--wait ms] [--selector sel]');
  process.exit(2);
}
if (!/^[a-z]+:\/\//i.test(url)) url = pathToFileURL(path.resolve(url)).href;

const width = Number(flag('width', '1440'));
const height = Number(flag('height', '1000'));
const scale = Number(flag('scale', '1'));
const waitMs = Number(flag('wait', '700'));
const full = has('full');
const selector = flag('selector');
const CHROME = process.env.CHROME || 'google-chrome';
const port = 9400 + Math.floor(Math.random() * 400);

const profile = mkdtempSync(path.join(tmpdir(), 'lumen-render-'));
const chrome = spawn(CHROME, [
  '--headless=new', '--no-sandbox', '--disable-gpu', '--hide-scrollbars',
  '--disable-extensions', '--disable-background-networking', '--no-first-run',
  '--disable-features=Translate,MediaRouter', '--mute-audio', '--force-color-profile=srgb',
  `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
  `--window-size=${width},${height}`, 'about:blank',
], { stdio: 'ignore' });

let ws = null;
let nextId = 1;
const pending = new Map();
const send = (method, params = {}) => new Promise((resolve, reject) => {
  const id = nextId++;
  pending.set(id, { resolve, reject });
  ws.send(JSON.stringify({ id, method, params }));
});
const evalJs = async (expression) => {
  const res = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (res.exceptionDetails) throw new Error(res.exceptionDetails.text || 'evaluate failed');
  return res.result?.value;
};

async function main() {
  let version = null;
  for (let i = 0; i < 80 && !version; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/version`);
      version = await res.json();
    } catch {
      await delay(120);
    }
  }
  if (!version) throw new Error('Chrome DevTools port did not open');

  const created = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json();
  ws = new WebSocket(created.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', reject, { once: true });
  });
  ws.addEventListener('message', (event) => {
    const msg = JSON.parse(typeof event.data === 'string' ? event.data : Buffer.from(event.data).toString('utf8'));
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message || JSON.stringify(msg.error)));
      else resolve(msg.result);
    }
  });

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width, height, deviceScaleFactor: scale, mobile: width <= 500,
  });
  await send('Page.navigate', { url });
  for (let i = 0; i < 100; i++) {
    const state = await evalJs('document.readyState');
    if (state === 'complete') break;
    await delay(100);
  }
  // Wait for web fonts and images.
  try {
    await evalJs('document.fonts ? document.fonts.ready.then(() => true) : true');
    await evalJs(`Promise.all(Array.from(document.images).filter(i => !i.complete).map(i => new Promise(r => { i.onload = i.onerror = r; }))).then(() => true)`);
  } catch { /* ignore */ }
  if (selector) {
    for (let i = 0; i < 60; i++) {
      const found = await evalJs(`Boolean(document.querySelector(${JSON.stringify(selector)}))`);
      if (found) break;
      await delay(100);
    }
  }
  await delay(waitMs);
  // Trigger reveal animations for full-page captures, then return to top.
  if (full) {
    await evalJs(`(async () => {
      const step = Math.max(300, window.innerHeight * 0.8);
      for (let y = 0; y < document.body.scrollHeight; y += step) { window.scrollTo(0, y); await new Promise(r => setTimeout(r, 60)); }
      window.scrollTo(0, 0);
      document.querySelectorAll('.reveal').forEach(el => el.classList.add('is-in'));
      return true;
    })()`);
    await delay(500);
  }

  const params = { format: 'png', fromSurface: true, captureBeyondViewport: full };
  if (full) {
    const metrics = await send('Page.getLayoutMetrics');
    const size = metrics.cssContentSize || metrics.contentSize;
    params.clip = { x: 0, y: 0, width: Math.ceil(size.width), height: Math.ceil(size.height), scale: 1 };
  }
  const shot = await send('Page.captureScreenshot', params);
  mkdirSync(path.dirname(path.resolve(out)), { recursive: true });
  writeFileSync(out, Buffer.from(shot.data, 'base64'));
  console.log(`saved ${out} (${width}x${height}${full ? ' full' : ''} @${scale}x)`);
  // Report overflow + JS errors for QA.
  const info = await evalJs(`JSON.stringify({scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth, scrollH: document.documentElement.scrollHeight})`);
  console.log(info);
}

main().catch((err) => {
  console.error('render failed:', err.message);
  process.exitCode = 1;
}).finally(async () => {
  try { ws?.close(); } catch { /* ignore */ }
  chrome.kill('SIGKILL');
  await delay(150);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* ignore */ }
});
