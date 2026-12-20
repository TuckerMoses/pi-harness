// Private upstream, not the MCP server presented to a Pi session.
import assert from 'node:assert/strict';
const { McpClient, StdioTransport, toLlmContent } = await import(process.env.PI_MCP);

export async function open(origin, frontend) {
  const client = new McpClient({ name: 'fixture-driver', version: '1', requestTimeoutMs: 10000 });
  const transport = new StdioTransport({
    command: process.execPath, args: ['/app/playwright-server.mjs'],
    env: { FIXTURE_ORIGIN: origin },
    maxMessageBytes: 2 ** 21,
  });
  async function call(name, args = {}) {
    const result = await client.callTool(name, args);
    if (result.isError) throw new Error(`${name} failed: ${result.content[0]?.text?.slice(0, 5000)}`);
    return toLlmContent(result);
  }
  try {
    await client.connect(transport);
    const schemas = new Map((await client.listTools()).map(t => [t.name, t.inputSchema.properties]));
    const required = ['browser_navigate', 'browser_take_screenshot', 'browser_mouse_click_xy'];
    if (frontend) required.push('browser_snapshot', 'browser_click');
    for (const name of required) assert(schemas.has(name), `missing tool ${name}`);
    const coords = schemas.get('browser_mouse_click_xy');
    assert(coords.x && coords.y, 'missing coordinate parameters');
    if (frontend) assert(schemas.get('browser_click').ref, 'missing reference parameter');
    await call('browser_navigate', { url: origin + '/' });
    const page = {
      async clickXY(x, y) {
        await call('browser_mouse_click_xy', { x, y });
      },
      async screenshot() {
        const blocks = await call('browser_take_screenshot', { type: 'png' });
        const image = blocks.find(block => block.type === 'image' && block.mimeType === 'image/png');
        assert(image, 'Playwright returned no inline PNG');
        return Buffer.from(image.data, 'base64');
      },
      close: () => client.close(),
    };
    if (!frontend) return page;
    return {
      ...page,
      async snapshot() {
        const blocks = await call('browser_snapshot');
        const text = blocks.map(block => block.text).join('\n');
        // Do not forward generated JS, page URLs or output paths.
        const tree = text.match(/```yaml\r?\n([\s\S]*?)\r?\n```/)?.[1];
        assert(tree, 'missing inline accessibility tree');
        return tree;
      },
      async clickRef(ref) {
        await call('browser_click', { ref });
      },
    };
  } catch (error) {
    await client.close();
    throw new Error(transport.stderr.slice(-800) || 'Playwright setup failed', { cause: error });
  }
}
