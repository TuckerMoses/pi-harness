// Own the narrow MCP connection. The model receives images and explicitly selected
// frontend observations, never server transcripts, filenames, endpoints or schemas.
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
const { McpClient, StdioTransport, toLlmContent } = await import(process.env.PI_MCP);
const [server, directory, mode] = process.argv.slice(2);
const frontend = mode === 'frontend';
const expected = frontend ? ['click_ref', 'click_xy', 'screenshot', 'snapshot'] : ['click_xy', 'screenshot'];
const client = new McpClient({ name: 'pi-bench-viewport', version: '1', requestTimeoutMs: 20000 });
async function read(name, args = {}) {
  const reply = await client.callTool(name, args);
  assert(!reply.isError && Object.keys(reply).length === 1);
  const blocks = toLlmContent(reply);
  assert.equal(blocks.length, 1);
  return blocks[0];
}
async function observe(name, args) {
  const block = await read(name, args);
  assert.equal(block.type, 'image');
  assert.equal(block.mimeType, 'image/png');
  const out = { image: block.data };
  if (frontend) {
    const tree = await read('snapshot');
    assert.equal(tree.type, 'text');
    assert(tree.text.length <= 16000);
    out.tree = tree.text;
  }
  process.stdout.write(JSON.stringify(out) + '\n');
}
try {
  await client.connect(new StdioTransport({ command: server, args: [directory], maxMessageBytes: 2 ** 21 }));
  assert.deepEqual((await client.listTools()).map(t => t.name).sort(), expected);
  await observe('screenshot');
  for await (const line of createInterface({ input: process.stdin })) {
    const action = JSON.parse(line);
    if (action.op === 'view') await observe('screenshot');
    else if (action.op === 'click') await observe('click_xy', { x: action.x, y: action.y });
    else if (frontend && action.op === 'ref') await observe('click_ref', { ref: action.ref });
    else throw new Error('invalid viewport action');
  }
} finally {
  await client.close();
}
