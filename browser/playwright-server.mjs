// Playwright MCP's CLI injects a TCP debugging port. Its public contextGetter
// API instead lets us supply a fresh non-persistent context over a private pipe.
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const origin = process.env.FIXTURE_ORIGIN;
assert.match(origin, /^http:\/\/127\.0\.0\.1:\d+$/);
const require = createRequire(process.env.PLAYWRIGHT_MCP);
const { createConnection } = require(process.env.PLAYWRIGHT_MCP);
const { chromium } = require('playwright');
const { StdioServerTransport } = await import(`${process.env.MCP_SDK}/server/stdio.js`);

const browser = await chromium.launch({
  executablePath: process.env.BROWSER_BIN, headless: true, chromiumSandbox: true,
});
try {
  const context = await browser.newContext({
    viewport: { width: 800, height: 480 }, acceptDownloads: false, serviceWorkers: 'block',
  });
  const server = await createConnection({
    capabilities: ['vision'], snapshot: { mode: 'none' }, codegen: 'none',
    network: { allowedOrigins: [origin] }, outputDir: '/tmp/artifacts', imageResponses: 'allow',
  }, async () => context);
  process.stdin.once('end', async () => {
    await server.close();
    await browser.close();
  });
  await server.connect(new StdioServerTransport());
} catch (error) {
  await browser.close();
  throw error;
}
