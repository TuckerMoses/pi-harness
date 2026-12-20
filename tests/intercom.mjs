// Exercise the pinned broker/client protocol. No Pi, inference, real broker or Herdr.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {once} from 'node:events';
import {existsSync} from 'node:fs';
import {setTimeout as sleep} from 'node:timers/promises';

const [base, loader] = process.argv.slice(2);
const {IntercomClient} = await import(`${base}/broker/client.ts`);
const broker = spawn(process.execPath, ['--import', loader, `${base}/broker/broker.ts`], {stdio:'inherit'});
const clients = [];
async function join(name, scope, id) {
  process.env.PI_INTERCOM_SCOPE_ID = scope;
  const client = new IntercomClient();
  clients.push(client);
  await client.connect({name, cwd:process.cwd(), model:'fixture', pid:process.pid,
    startedAt:Date.now(), lastActivity:Date.now()}, id);
  return client;
}
try {
  for (let i=0; i<80 && !existsSync(`${process.env.PI_CODING_AGENT_DIR}/intercom/broker.sock`); i++) await sleep(50);
  const front = await join('frontend', 'job-one');
  const back = await join('backend', 'job-one');
  const stranger = await join('backend', 'job-two');
  const roster = await front.listSessions();
  assert(roster.some(s => s.id === back.sessionId));
  assert(!roster.some(s => s.id === stranger.sessionId));
  const denied = await front.send(stranger.sessionId, {text: 'unrelated job'});
  assert.equal(denied.delivered, false);
  assert.equal(denied.code, 'E_TARGET_NOT_FOUND');
  const incoming = once(back, 'message', {signal:AbortSignal.timeout(3000)});
  await front.send(back.sessionId, {text:'Is price in cents?', noWake:true});
  const [from, question] = await incoming;
  assert.equal(from.id, front.sessionId);
  assert.equal(question.content.text, 'Is price in cents?');
  const reply = once(front, 'message', {signal:AbortSignal.timeout(3000)});
  await back.send(front.sessionId, {text:'Yes', noWake:true});
  assert.equal((await reply)[1].content.text, 'Yes');
  const twin = await join('backend', 'job-one');
  const duplicate = await front.send('backend', {text:'ambiguous name'});
  assert.equal(duplicate.delivered, false);
  assert.match(duplicate.reason, /ambiguous|multiple/i);
  const id = back.sessionId;
  await twin.disconnect();
  await back.disconnect();
  for (let i=0; i<30; i++) {
    if (!(await front.listSessions()).some(s => s.name === 'backend')) break;
    await sleep(20);
  }
  assert(!(await front.listSessions()).some(s => s.name === 'backend'));
  const queued = await front.send(id, {text:'stale', noWake:true});
  assert.equal(queued.delivery, 'queued');
  console.log('intercom: bidirectional delivery, scope separation, ambiguous name rejection, stale recipient queued');
} finally {
  await Promise.allSettled(clients.map(c => c.disconnect()));
  broker.kill('SIGTERM');
}
