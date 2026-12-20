// Independent diagnostic backend. Only the Frontend path inspects the page.
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';

async function* messages(stream) {
  let pending = '';
  for await (const chunk of stream.setEncoding('utf8')) {
    const frames = (pending + chunk).split('\0');
    pending = frames.pop();
    for (const frame of frames) yield JSON.parse(frame);
  }
  throw new Error('browser closed its DevTools pipe');
}

export async function open(origin, frontend) {
  const browser = spawn(process.env.BROWSER_BIN, [
    '--headless', '--remote-debugging-pipe', '--user-data-dir=/tmp/profile', '--no-first-run',
    '--disable-background-networking', '--disable-sync', '--disable-extensions', 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe', 'pipe', 'pipe'] });
  let diagnostic = '';
  browser.stderr.on('data', chunk => { diagnostic = (diagnostic + chunk).slice(-1200); });
  const replies = messages(browser.stdio[4]);
  let id = 0, sessionId;
  async function call(method, params = {}) {
    browser.stdio[3].write(JSON.stringify({ id: ++id, sessionId, method, params }) + '\0');
    while (true) {
      const { value } = await replies.next();
      if (value.id !== id) continue;
      if (value.error) throw new Error(`${method}: ${value.error.message}`);
      return value.result;
    }
  }
  try {
    const { targetId } = await call('Target.createTarget', { url: 'about:blank' });
    ({ sessionId } = await call('Target.attachToTarget', { targetId, flatten: true }));
    await call('Emulation.setDeviceMetricsOverride', { width: 800, height: 480, deviceScaleFactor: 1, mobile: false });
    await call('Page.enable');
    const nav = await call('Page.navigate', { url: origin + '/' });
    assert(!nav.errorText);
    while ((await replies.next()).value.method !== 'Page.loadEventFired') { /* wait for this page */ }
  } catch (error) {
    browser.kill();
    throw new Error(diagnostic, { cause: error });
  }

  async function clickXY(x, y) {
    for (const type of ['mousePressed', 'mouseReleased']) {
      await call('Input.dispatchMouseEvent', { type, x, y, button: 'left', clickCount: 1 });
    }
  }
  const page = {
    clickXY,
    async screenshot() {
      const { data } = await call('Page.captureScreenshot', { format: 'png' });
      return Buffer.from(data, 'base64');
    },
    close() { browser.kill(); },
  };
  if (!frontend) return page;
  return {
    ...page,
    async snapshot() {
      const { nodes } = await call('Accessibility.getFullAXTree');
      return nodes.filter(n => !n.ignored && n.name?.value && n.backendDOMNodeId)
        .map(n => `- ${n.role.value} ${JSON.stringify(n.name.value)} [ref=e${n.backendDOMNodeId}]`).join('\n');
    },
    async clickRef(ref) {
      const { model: { content } } = await call('DOM.getBoxModel', { backendNodeId: Number(ref.slice(1)) });
      await clickXY((content[0] + content[4]) / 2, (content[1] + content[5]) / 2);
    },
  };
}
