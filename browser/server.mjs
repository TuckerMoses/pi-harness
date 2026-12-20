// This is a new, narrow server, never an MCP proxy. Upstream schemas, errors,
// resources, result metadata and Playwright's action transcripts stay private.
import assert from 'node:assert/strict';
import { fixture } from './fixture.mjs';
import { open } from './driver.mjs';

const sdk = process.env.MCP_SDK;
const { Server } = await import(`${sdk}/server/index.js`);
const { StdioServerTransport } = await import(`${sdk}/server/stdio.js`);
const { ListToolsRequestSchema, CallToolRequestSchema } = await import(`${sdk}/types.js`);
const profile = process.env.BROWSER_PROFILE;
assert(['user', 'frontend'].includes(profile));
const frontend = profile === 'frontend';
const server = new Server({ name: 'fixture', version: '1' }, { capabilities: { tools: {} } });

function tool(name, description, properties = {}) {
  return { name, description, inputSchema: {
    type: 'object', properties, required: Object.keys(properties), additionalProperties: false,
  } };
}
const tools = [
  tool('screenshot', 'View the current 800×480 viewport.'),
  tool('click_xy', 'Left click at viewport coordinates and return the new image.', {
    x: { type: 'integer', minimum: 0, maximum: 799 },
    y: { type: 'integer', minimum: 0, maximum: 479 },
  }),
];
if (frontend) tools.push(
  tool('snapshot', 'Read the current accessibility tree and element references.'),
  tool('click_ref', 'Click a reference from the last snapshot and return the new image.', {
    ref: { type: 'string', pattern: '^e[0-9]{1,8}$' },
  }),
);

let site, page, busy = false, failed = false;
let refs = new Set();
function allowed(name, args) {
  const schema = tools.find(t => t.name === name)?.inputSchema;
  if (!schema || Object.keys(args).length !== schema.required.length) return false;
  return schema.required.every(key => {
    if (!Object.hasOwn(args, key)) return false;
    const rule = schema.properties[key], value = args[key];
    if (key === 'ref') return typeof value === 'string' && refs.has(value);
    return Number.isInteger(value) && value >= rule.minimum && value <= rule.maximum;
  });
}

async function interact(name, args) {
  if (!page) {
    site = await fixture();
    page = await open(site.origin, frontend);
  }
  site.check();
  if (name === 'snapshot') {
    const text = await page.snapshot();
    assert(text && text.length <= 16000);
    refs = new Set(Array.from(text.matchAll(/\[ref=(e[0-9]{1,8})\]/g), m => m[1]));
    return { type: 'text', text };
  }
  if (name !== 'screenshot') {
    refs.clear();
    if (name === 'click_xy') await page.clickXY(args.x, args.y);
    else await page.clickRef(args.ref);
    site.check();
  }
  const png = await page.screenshot();
  assert(png.length < 2 ** 20 && png.subarray(0, 8).toString('hex') === '89504e470d0a1a0a');
  assert.equal(png.readUInt32BE(16), 800);
  assert.equal(png.readUInt32BE(20), 480);
  return { type: 'image', mimeType: 'image/png', data: png.toString('base64') };
}

const refused = { isError: true, content: [{ type: 'text', text: 'Action unavailable.' }] };
server.setRequestHandler(ListToolsRequestSchema, () => ({ tools }));
server.setRequestHandler(CallToolRequestSchema, async ({ params: { name, arguments: args = {} } }) => {
  if (busy || failed || !allowed(name, args)) return refused;
  busy = true;
  try {
    return { content: [await interact(name, args)] };
  } catch (error) {
    failed = true;
    if (process.env.PI_BIN) console.error(error); // diagnostics only in the sealed check
    await close();
    return refused;
  } finally {
    busy = false;
  }
});
async function close() {
  site?.close();
  await page?.close();
}
process.stdin.once('end', close);
await server.connect(new StdioServerTransport());
