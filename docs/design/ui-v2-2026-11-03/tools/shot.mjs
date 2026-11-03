#!/usr/bin/env node
/*
 * shot.mjs — one deterministic screenshot through the Chrome DevTools Protocol.
 *
 * Usage:
 *   node tools/shot.mjs <file-url> <css-width> <css-height> <scale> <out.png>
 *
 * Why this exists: Chrome 156's --headless=new --window-size on macOS lays the
 * page out at a viewport that differs from the screenshot surface (87 px of
 * window chrome), so --screenshot either clips the status line or leaves a
 * blank band. CDP Emulation.setDeviceMetricsOverride sets the layout viewport
 * exactly, and Page.captureScreenshot captures exactly that viewport at the
 * requested device scale factor.
 */
import { spawn } from 'node:child_process';
import { setTimeout as delay } from 'node:timers/promises';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

const [url, widthArg, heightArg, scaleArg, out, settleArg] = process.argv.slice(2);
if (!url || !widthArg || !heightArg || !scaleArg || !out) {
  console.error('usage: shot.mjs <file-url> <width> <height> <scale> <out.png> [settle-ms]');
  process.exit(2);
}
const width = Number(widthArg);
const height = Number(heightArg);
const scale = Number(scaleArg);
const settle = Number(settleArg || 250);
if (!Number.isInteger(width) || !Number.isInteger(height) || !Number.isFinite(scale) || scale <= 0) {
  console.error('shot.mjs: width, height and scale must be positive numbers');
  process.exit(2);
}

const chrome = process.env.CHROME_BIN || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const profile = await fs.mkdtemp(path.join(os.tmpdir(), 'infibooth-cdp-'));
const portFile = path.join(profile, 'DevToolsActivePort');

const proc = spawn(chrome, [
  '--headless=new',
  '--disable-gpu',
  '--hide-scrollbars',
  '--no-first-run',
  '--no-default-browser-check',
  '--disable-default-apps',
  '--disable-sync',
  '--disable-component-update',
  '--disable-background-networking',
  '--metrics-recording-only',
  '--allow-file-access-from-files',
  '--force-device-scale-factor=1',
  '--remote-debugging-port=0',
  `--user-data-dir=${profile}`,
  'about:blank',
], { stdio: ['ignore', 'ignore', 'ignore'] });

let ws;
let nextId = 1;
const pending = new Map();
const listeners = new Map();

function fail(message) {
  console.error(`shot.mjs: ${message}`);
  try { proc.kill('SIGKILL'); } catch {}
  process.exit(1);
}

async function readPort() {
  for (let i = 0; i < 200; i += 1) {
    try {
      const text = await fs.readFile(portFile, 'utf8');
      const [port, wsPath] = text.trim().split('\n');
      if (port && wsPath) return { port: Number(port), wsPath };
    } catch {}
    if (proc.exitCode !== null) fail(`chrome exited with code ${proc.exitCode} before DevTools was ready`);
    await delay(50);
  }
  fail('timed out waiting for Chrome DevTools port');
}

function send(method, params = {}, sessionId) {
  const id = nextId++;
  const payload = { id, method, params };
  if (sessionId) payload.sessionId = sessionId;
  ws.send(JSON.stringify(payload));
  return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
}

function waitEvent(method, sessionId) {
  return new Promise((resolve) => {
    const key = `${method}:${sessionId || ''}`;
    const list = listeners.get(key) || [];
    list.push(resolve);
    listeners.set(key, list);
  });
}

function dispatch(message) {
  if (message.id) {
    const entry = pending.get(message.id);
    if (!entry) return;
    pending.delete(message.id);
    if (message.error) entry.reject(new Error(`${message.error.code}: ${message.error.message}`));
    else entry.resolve(message.result);
    return;
  }
  if (message.method) {
    const key = `${message.method}:${message.sessionId || ''}`;
    const list = listeners.get(key);
    if (list && list.length) {
      const resolve = list.shift();
      resolve(message.params);
    }
  }
}

try {
  const { port, wsPath } = await readPort();
  const wsUrl = `ws://127.0.0.1:${port}${wsPath}`;
  ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', () => reject(new Error('DevTools websocket failed')), { once: true });
  });
  ws.addEventListener('message', (event) => {
    try { dispatch(JSON.parse(event.data)); } catch {}
  });

  const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
  await send('Page.enable', {}, sessionId);
  await send('Runtime.enable', {}, sessionId);
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: scale,
    mobile: false,
    screenWidth: width,
    screenHeight: height,
  }, sessionId);

  const loaded = waitEvent('Page.loadEventFired', sessionId);
  await send('Page.navigate', { url }, sessionId);
  await loaded;

  // Let local fonts and every image settle before capturing.
  await send('Runtime.evaluate', {
    expression: `Promise.all([
      document.fonts ? document.fonts.ready : Promise.resolve(),
      ...Array.from(document.images).map((img) => img.decode().catch(() => {}))
    ]).then(() => new Promise((resolve) => setTimeout(resolve, ${settle})))`,
    awaitPromise: true,
    returnByValue: true,
  }, sessionId);

  const { data } = await send('Page.captureScreenshot', {
    format: 'png',
    fromSurface: true,
    captureBeyondViewport: false,
  }, sessionId);
  await fs.writeFile(out, Buffer.from(data, 'base64'));
  try { await send('Browser.close'); } catch {}
  proc.kill('SIGTERM');
} catch (error) {
  fail(error && error.message ? error.message : String(error));
} finally {
  try { ws && ws.close(); } catch {}
  await delay(100);
  try { proc.kill('SIGKILL'); } catch {}
  try { await fs.rm(profile, { recursive: true, force: true }); } catch {}
}
