// A fixed reference path, not a policy exposed to agents.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import http from 'node:http';
import { once } from 'node:events';
import { createHash } from 'node:crypto';

assert.notEqual(process.getuid(), 0);
assert.match(process.argv[2], /^net:\[\d+\]$/);
assert.notEqual(fs.readlinkSync('/proc/self/ns/net'), process.argv[2]);
assert.deepEqual(fs.readFileSync('/proc/net/dev', 'utf8').trimEnd().split('\n').slice(2)
  .map(line => line.split(':')[0].trim()), ['lo']);
const task = JSON.parse(fs.readFileSync('/tasks.json')).find(t => t.task_id === 431);
assert.equal(task.revision, 2);
const origin = 'http://localhost:7770';
const target = task.eval.find(e => e.evaluator === 'NetworkEventEvaluator').expected;
const start = task.start_urls.map(url => url.replace('__SHOPPING__', origin));
assert.equal(start.length, 3);
const { chromium } = await import(process.env.PLAYWRIGHT);
// Reproduce the upstream port mapping inside the isolated loopback namespace.
const agent = new http.Agent({keepAlive: false});
const proxy = http.createServer((req, res) => {
  if (req.headers.host !== 'localhost:7770' || !req.url.startsWith('/')) return res.writeHead(400).end();
  const upstream = http.request({ agent, host: '127.0.0.1', port: 80, path: req.url, headers: req.headers, method: req.method }, reply => {
    res.writeHead(reply.statusCode, reply.headers); reply.pipe(res);
  });
  upstream.on('error', () => res.writeHead(502).end());
  req.pipe(upstream);
});
proxy.listen(7770, '127.0.0.1');
await once(proxy, 'listening');
let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.BROWSER_BIN, chromiumSandbox: true, headless: true,
    args: ['--host-resolver-rules=MAP localhost 127.0.0.1'] });
  const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, serviceWorkers: 'block' });
  context.setDefaultTimeout(12000);
  await context.route('**/*', route => {
    const request = route.request();
    const url = new URL(request.url());
    const allowed = url.origin === origin && (request.method() === 'GET' ||
      (request.method() === 'POST' && url.pathname.startsWith('/checkout/cart/add/')));
    return allowed ? route.continue() : route.abort();
  });
  const pages = [];
  for (const url of start) {
    const tab = await context.newPage();
    pages.push(tab);
    const response = await tab.goto(url, { waitUntil: 'domcontentloaded' });
    assert.equal(response.status(), 200);
  }
  const renderers = fs.readdirSync('/proc').filter(pid => /^\d+$/.test(pid)).filter(pid => {
    try {
      const args = fs.readFileSync(`/proc/${pid}/cmdline`, 'utf8').split(/[\0\s]+/);
      assert(!args.includes('--no-sandbox'));
      if (!args.includes('--type=renderer')) return false;
      const status = fs.readFileSync(`/proc/${pid}/status`, 'utf8');
      assert.match(status, /^NSpid:\s+\d+\s+\d+/m);
      assert.match(status, /^Seccomp:\s+2$/m);
      assert.match(status, /^NoNewPrivs:\s+1$/m);
      return true;
    } catch (error) {
      if (!['ENOENT', 'ESRCH'].includes(error.code)) throw error;
      return false;
    }
  });
  assert.ok(renderers.length);
  const products = await Promise.all(pages.map(p => p.locator('#product_addtocart_form [name="product"]').inputValue()));
  const page = pages[products.indexOf(target.post_data.item)];
  assert.ok(page, 'The expected product must be present in one of the tabs');
  const title = (await page.locator('h1.page-title').innerText()).trim();
  assert.ok(title.length > 10);
  if (process.argv[3] === 'navigate') {
    const { navigate } = await import('./coordinates.mjs');
    await navigate(context, pages, origin, title, target);
  } else await reference(page, title);
} finally {
  if (browser) await browser.close();
  proxy.close();
  proxy.closeAllConnections();
  agent.destroy();
}
// Output is already flushed. Do not wait for idle sockets.
process.exit(0);

async function reference(page, title) {
  const images = [];
  const screenshot = async () => {
    const bytes = await page.screenshot({ animations: 'disabled' });
    images.push(bytes.toString('base64'));
    return createHash('sha256').update(bytes).digest('hex');
  };
  const before = await screenshot();
  const [response] = await Promise.all([
    page.waitForResponse(r => r.request().method() === target.http_method && r.url().startsWith(origin + '/checkout/cart/add/')),
    page.locator('#product-addtocart-button').click(),
  ]);
  const request = response.request();
  const path = new URL(request.url()).pathname.replace(/\/$/, '');
  assert.ok(new RegExp(target.url.replace('__SHOPPING__', '')).test(path));
  assert.equal(response.status(), 200);
  const form = await new Response(request.postDataBuffer(), { headers: {
    'content-type': request.headers()['content-type'],
  }}).formData();
  const fields = Object.entries(target.post_data).every(([key, expected]) => form.get(key) === expected);
  const notice = page.locator('[data-ui-id="message-success"]').first();
  await notice.waitFor({state:'visible'});
  const msg = await notice.innerText();
  assert.match(msg, /you added .* to your shopping cart/i);
  const confirmation = await screenshot();
  const cart = await page.goto(origin + '/checkout/cart/');
  assert.equal(cart.status(), 200);
  await page.reload();
  const items = page.locator('.cart.item .product-item-name');
  const names = (await items.allInnerTexts()).map(s => s.trim());
  const empty = await page.locator('.cart-empty').isVisible();
  const quantity = empty ? 0 : Number(await page.locator('.cart.item input.qty').first().inputValue());
  assert.ok(empty ? names.length === 0 : (names.length === 1 && names[0] === title && quantity === 1));
  const output = JSON.stringify({ task: task.task_id, tabs: start.length, correctProductEndpoint: true,
    expectedForm: fields, successMessage: true, persisted: !empty, quantity,
    screenshots: { before, confirmation, reopened: await screenshot() }, images });
  await new Promise((resolve, reject) => process.stdout.write(output, err => err ? reject(err) : resolve()));
}
