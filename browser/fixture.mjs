import assert from 'node:assert/strict';
import { once } from 'node:events';
import { readFileSync, readdirSync, readlinkSync } from 'node:fs';
import { createServer } from 'node:http';
import { networkInterfaces } from 'node:os';

// Check the boundary before binding even loopback. Never probe a host service.
assert.match(process.env.HOST_NET, /^net:\[\d+\]$/);
assert.notEqual(readlinkSync('/proc/self/ns/net'), process.env.HOST_NET);
assert.deepEqual(Object.keys(networkInterfaces()), ['lo']);
assert.notEqual(process.getuid(), 0);

// Require a Chromium renderer inside its own PID namespace with seccomp active.
function checkSandbox() {
  let renderer = false;
  for (const pid of readdirSync('/proc').filter(name => /^\d+$/.test(name))) {
    try {
      // Chromium can rewrite its process title into a single argv entry.
      const args = readFileSync(`/proc/${pid}/cmdline`, 'utf8').split(/[\0\s]+/);
      assert(!args.includes('--no-sandbox'), 'browser disabled its sandbox');
      if (!args.includes('--type=renderer')) continue;
      const status = readFileSync(`/proc/${pid}/status`, 'utf8');
      assert.match(status, /^NSpid:\s+\d+\s+\d+/m);
      assert.match(status, /^Seccomp:\s+2$/m);
      assert.match(status, /^NoNewPrivs:\s+1$/m);
      renderer = true;
    } catch (error) {
      if (error.code !== 'ENOENT' && error.code !== 'ESRCH') throw error;
    }
  }
  assert(renderer, 'no sandboxed renderer found');
}

const preview = process.env.BROWSER_PREVIEW === '1';
const policy = preview ? [
  "default-src 'none'", "base-uri 'none'", "frame-ancestors 'none'", "form-action 'none'",
  "sandbox allow-scripts allow-same-origin", "script-src 'self' 'unsafe-inline'",
  "style-src 'self' 'unsafe-inline'", "img-src 'self' data:", "font-src 'self'", "worker-src 'none'",
].join('; ') : "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:";

function assets() {
  if (!preview) return new Map([['/', ['text/html; charset=utf-8', readFileSync('/app/site.html')]]]);
  // The host validator passed a sealed byte bundle, not a directory. No URL
  // interpolation, decoding, path resolution, directory index or SPA fallback.
  const files = new Map();
  for (const [path, mime, data] of JSON.parse(readFileSync('/app/demo.json', 'utf8'))) {
    files.set(path, [mime, Buffer.from(data, 'base64')]);
  }
  assert(files.has('/index.html'));
  files.set('/', files.get('/index.html'));
  return files;
}

export async function fixture() {
  const files = assets();
  let served = false;
  const site = createServer((req, res) => {
    const path = preview ? req.url.split('?', 1)[0] : req.url;
    if (req.method !== 'GET' || req.headers.host !== host || !files.has(path)) {
      res.writeHead(404).end();
      return;
    }
    if (path === '/') served = true;
    const [mime, data] = files.get(path);
    res.writeHead(200, {
      'Content-Type': mime, 'Content-Security-Policy': policy,
      'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer',
      'Cross-Origin-Resource-Policy': 'same-origin', 'Cache-Control': 'no-store',
    }).end(data);
  });
  site.listen(0, '127.0.0.1');
  await once(site, 'listening');
  const { port } = site.address();
  const host = `127.0.0.1:${port}`;
  return {
    origin: `http://${host}`,
    check() {
      assert(served, 'fixture was not requested');
      // The fixture must be the only TCP listener, even on private loopback.
      const listeners = ['tcp', 'tcp6'].flatMap(table =>
        readFileSync(`/proc/net/${table}`, 'utf8').trim().split('\n').slice(1)
          .map(row => row.trim().split(/\s+/)).filter(cols => cols[3] === '0A').map(cols => cols[1]));
      assert.deepEqual(listeners, [`0100007F:${port.toString(16).toUpperCase().padStart(4, '0')}`]);
      checkSandbox();
    },
    close() { site.close(); },
  };
}
