// Fixed WebArena shopping workflow only. Do not serialize Playwright objects or DOM text to Pi.
import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';

async function emit(value) {
  const line = JSON.stringify(value) + '\n';
  await new Promise((resolve, reject) => process.stdout.write(line, e => e ? reject(e) : resolve()));
}

const bounded = (x, n) => Number.isInteger(x) && x >= 0 && x < n;

export async function navigate(context, pages, origin, title, expected) {
  const adds = [];
  context.on('response', reply => {
    const req = reply.request();
    if (req.method() === 'POST' && req.url().startsWith(origin + '/checkout/cart/add/')) adds.push(reply);
  });
  const frame = async page => (await page.screenshot({ animations: 'disabled' })).toString('base64');
  const input = createInterface({ input: process.stdin });
  await emit({ images: await Promise.all(pages.map(frame)) });
  let finished = false;
  const observed = { successNotice: false, cartViewed: false, emptyCartSeen: false };
  let steps = 0;
  for await (const line of input) {
    assert(line.length < 160);
    const action = JSON.parse(line);
    assert(++steps <= 8);
    if (action.op === 'finish') {
      finished = true;
      break;
    }
    assert(bounded(action.tab - 1, 3) && Number.isInteger(action.tab));
    const page = pages[action.tab - 1];
    await page.bringToFront();
    if (action.op === 'click') {
      assert(bounded(action.x, 1280) && bounded(action.y, 800));
      await page.mouse.click(action.x, action.y);
    } else if (action.op === 'scroll') {
      assert(Number.isInteger(action.dy) && Math.abs(action.dy) <= 750);
      await page.mouse.wheel(0, action.dy);
    } else assert(action.op === 'view');
    // Same settling allowance for both conditions. No page contents in reply metadata.
    await page.waitForTimeout(1200);
    await page.waitForLoadState('domcontentloaded');
    assert.equal(new URL(page.url()).origin, origin);
    const image = await frame(page);
    observed.successNotice ||= await page.locator('[data-ui-id="message-success"]').first().isVisible();
    observed.cartViewed ||= new URL(page.url()).pathname.startsWith('/checkout/cart/');
    observed.emptyCartSeen ||= await page.locator('.cart-empty').isVisible();
    await emit({ images: [image] });
  }
  input.close();
  assert(finished);
  const correct = [];
  for (const reply of adds) {
    const request = reply.request();
    const path = new URL(request.url()).pathname.replace(/\/$/, '');
    const form = await new Response(request.postDataBuffer(), {
      headers: { 'content-type': request.headers()['content-type'] },
    }).formData();
    correct.push(reply.status() === 200 && new RegExp(expected.url.replace('__SHOPPING__', '')).test(path)
      && Object.entries(expected.post_data).every(([k, v]) => form.get(k) === v));
  }
  // Only after the model has committed to an outcome, inspect the site's actual state in a new tab.
  const cart = await context.newPage();
  const response = await cart.goto(origin + '/checkout/cart/');
  assert.equal(response.status(), 200);
  await cart.reload();
  const rows = cart.locator('.cart.item .product-item-name');
  const names = (await rows.allInnerTexts()).map(s => s.trim());
  const empty = await cart.locator('.cart-empty').isVisible();
  assert(empty ? names.length === 0 : names.length > 0);
  const persisted = names.length === 1 && names[0] === title &&
    Number(await cart.locator('.cart.item input.qty').first().inputValue()) === 1;
  await emit({ oracle: { ...observed, addCount: adds.length, expectedAdd: correct.length === 1 && correct[0],
    empty, persisted } });
}
