// No model endpoint or agent session. Pi CLI discovery and tool calls both run
// inside this profile's private namespace, with the same stdio entry point.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
const { McpClient, StdioTransport, toLlmContent } = await import(process.env.PI_MCP);

const profile = process.env.BROWSER_PROFILE;
const frontend = profile === 'frontend';
const expected = frontend ? ['click_ref', 'click_xy', 'screenshot', 'snapshot'] : ['click_xy', 'screenshot'];
const exposure = Object.fromEntries(expected.map(name => [name, 'direct']));
const stdio = { command: process.execPath, args: ['/app/server.mjs'] };
const config = { autoEnableCodemode: false, mcpServers: { fixture: {
  ...stdio, exposure: 'hidden', toolExposure: exposure,
} } };
mkdirSync('/tmp/agent');
writeFileSync('/tmp/agent/mcp.json', JSON.stringify(config));
const report = JSON.parse(execFileSync(process.env.PI_BIN, ['--agent-dir', '/tmp/agent', 'mcp', 'list', '--json'],
  { timeout: 10000, encoding: 'utf8', stdio: ['ignore', 'pipe', 'inherit'] }));
assert.deepEqual(report.errors, []);
assert.equal(report.servers.length, 1);
const [server] = report.servers;
assert.equal(server.name, 'fixture');
assert.equal(server.state, 'connected');
assert.equal(server.exposure, 'hidden');
assert.deepEqual(server.toolExposure, exposure);
assert.deepEqual(server.tools.sort(), expected);
assert(!server.resources);

const client = new McpClient({ name: 'fixture-check', version: '1', requestTimeoutMs: 15000 });
async function deny(name, args = {}) {
  const result = await client.callTool(name, args);
  assert.equal(result.isError, true, `unexpected success: ${name}`);
  assert.deepEqual(result.content, [{ type: 'text', text: 'Action unavailable.' }]);
}
async function read(name, args = {}) {
  const result = await client.callTool(name, args);
  assert(!result.isError, `failed: ${name}`);
  assert.deepEqual(Object.keys(result), ['content']);
  const blocks = toLlmContent(result);
  assert.equal(blocks.length, 1);
  assert.deepEqual(blocks, result.content);
  return blocks[0];
}
async function image(name = 'screenshot', args) {
  const block = await read(name, args);
  assert.equal(block.type, 'image');
  assert.equal(block.mimeType, 'image/png');
  const png = Buffer.from(block.data, 'base64');
  assert.equal(png.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 800);
  assert.equal(png.readUInt32BE(20), 480);
  return png;
}
try {
  await client.connect(new StdioTransport({ ...stdio, stderr: 'inherit' }));
  assert.deepEqual(Object.keys(client.serverCapabilities), ['tools']);
  const tools = await client.listTools();
  assert.deepEqual(tools.map(t => t.name).sort(), expected);
  for (const { name, inputSchema } of tools) {
    const args = name === 'click_ref' ? ['ref'] : name === 'click_xy' ? ['x', 'y'] : [];
    assert.deepEqual(Object.keys(inputSchema.properties), args);
    assert.deepEqual(inputSchema.required, args);
    assert.equal(inputSchema.additionalProperties, false);
  }
  for (const name of ['browser_navigate', 'browser_evaluate', 'browser_run_code', 'browser_file_upload',
    'browser_snapshot', 'browser_take_screenshot', 'read', 'bash']) await deny(name);
  if (!frontend) await deny('snapshot');
  await deny('click_ref', { ref: 'e1' });
  await deny('screenshot', { filename: 'test.png' });
  await deny('screenshot', { url: 'not-an-origin' });
  for (const args of [{ x: -1, y: 0 }, { x: 800, y: 0 }, { x: 0, y: 480 }, { x: 0.5, y: 1 },
    { x: '1', y: 1 }, { x: 0 }, { x: 1, y: 1, ref: 'e1' }]) await deny('click_xy', args);

  const before = await image();
  let after;
  if (frontend) {
    const tree = (await read('snapshot')).text;
    const ref = tree.match(/button "Light lantern"[^\n]*\[ref=(e\d+)\]/)?.[1];
    assert(ref && !tree.includes('Lantern lit'));
    await deny('click_ref', { ref: 'button' });
    after = await image('click_ref', { ref });
    await deny('click_ref', { ref }); // references consumed by interaction
    assert.match((await read('snapshot')).text, /button "Lantern lit"/);
  } else {
    // Hand-selected from the rendered fixture; no tree, selectors or page script.
    const miss = await image('click_xy', { x: 0, y: 0 });
    assert(before.equals(miss), 'a click outside the button changed the image');
    after = await image('click_xy', { x: 240, y: 242 });
  }
  assert(!before.equals(after), 'click did not change the image');
  assert(after.equals(await image()), 'post-click screenshot was not stable');
  const backend = process.env.PLAYWRIGHT_MCP ? 'Playwright MCP' : 'CDP control';
  console.error(`${backend} ${profile}: Pi direct [${expected.join(', ')}], denials, click, 800×480 PNG passed`);
  process.stdout.write(after);
} finally {
  await client.close();
}
