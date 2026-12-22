// Count edit and write calls per model, so tuning rests on evidence. Only numbers
// are stored: never a path, file content, prompt or error text.
import { chmodSync, closeSync, constants, fchmodSync, fstatSync, lstatSync, mkdirSync, openSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import { DatabaseSync } from 'node:sqlite';
import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';

type Counts = {calls: number; failed: number; fixed: number};
const patience = 200; // Milliseconds in total, however many sessions are writing.
const folder = () => join(homedir(), '.local/state/pi-harness');
const store = () => join(folder(), 'edit-counts.sqlite');

function prepare() {
  mkdirSync(folder(), {recursive: true, mode: 0o700});
  const dir = lstatSync(folder());
  if (!dir.isDirectory() || dir.uid !== process.getuid?.()) throw Error('Unexpected state directory');
  if (dir.mode & 0o077) chmodSync(folder(), 0o700);
  const fd = openSync(store(), constants.O_RDWR | constants.O_CREAT | constants.O_NOFOLLOW | constants.O_NONBLOCK, 0o600);
  try {
    const file = fstatSync(fd);
    if (!file.isFile() || file.uid !== process.getuid?.()) throw Error('Unexpected count file');
    if (file.mode & 0o077) fchmodSync(fd, 0o600);
  } finally { closeSync(fd); }
}

function add(rows: Map<string, Counts>) {
  prepare();
  const started = Date.now();
  const db = new DatabaseSync(store(), {timeout: patience});
  try {
    db.exec('BEGIN IMMEDIATE');
    // A commit can wait again, for readers. Leave it only what remains.
    db.exec(`PRAGMA busy_timeout = ${Math.max(0, patience - (Date.now() - started))}`);
    db.exec('CREATE TABLE IF NOT EXISTS edits (model TEXT PRIMARY KEY, calls INTEGER NOT NULL, failed INTEGER NOT NULL, fixed INTEGER NOT NULL)');
    const row = db.prepare('INSERT INTO edits VALUES (?, ?, ?, ?) ON CONFLICT (model) DO UPDATE SET ' +
      'calls = calls + excluded.calls, failed = failed + excluded.failed, fixed = fixed + excluded.fixed');
    for (const [model, {calls, failed, fixed}] of rows) row.run(model, calls, failed, fixed);
    db.exec('COMMIT');
  } finally { db.close(); } // Closing rolls back an unfinished transaction.
}

/** One line per model with data; none if the store is missing or unreadable. */
export function editTotals(catalog: Record<string, string>): string[] {
  try {
    if (!lstatSync(store()).isFile()) return [];
    const db = new DatabaseSync(store(), {readOnly: true, timeout: patience});
    try {
      return db.prepare('SELECT model, calls, failed, fixed FROM edits ORDER BY model').all().map(row => {
        const name = Object.keys(catalog).find(key => catalog[key] === row.model) ?? row.model;
        return `Edits by ${name}: ${row.calls} tried, ${row.failed} failed, ${row.fixed} of those fixed in the same turn`;
      });
    } finally { db.close(); }
  } catch { return []; }
}

export default function edits(pi: ExtensionAPI) {
  const paths = new Map<string, string | undefined>(); // Running calls. Memory only.
  const ran = new Set<string>();
  const broken = new Map<string, number>(); // Failures per file in this turn. Memory only.
  const unsaved = new Map<string, Counts>();
  function save() {
    if (!unsaved.size) return;
    // On failure keep the numbers for the next attempt. Never disturb the turn.
    try { add(unsaved); unsaved.clear(); } catch { /* Locked, damaged or unwritable. */ }
  }
  pi.on('tool_execution_start', ({toolCallId, toolName, args}, ctx) => {
    if (toolName !== 'edit' && toolName !== 'write') return;
    const path = args?.path;
    paths.set(toolCallId, typeof path === 'string' ?
      resolve(ctx.cwd, path.replace(/^@/, '').replace(/^~(?=\/|$)/, homedir())) : undefined);
  });
  // Pi skips this event for a call that a permission, role or abort stopped.
  pi.on('tool_result', ({toolCallId}) => { if (paths.has(toolCallId)) ran.add(toolCallId); });
  pi.on('tool_execution_end', ({toolCallId, result, isError}, ctx) => {
    if (!paths.has(toolCallId)) return;
    const path = paths.get(toolCallId);
    paths.delete(toolCallId);
    // Arguments that do not fit the tool never run either, but are the model's own failure.
    const malformed = isError && String(result?.content?.[0]?.text).startsWith('Validation failed for tool');
    if ((!ran.delete(toolCallId) && !malformed) || (isError && ctx.signal?.aborted) || !ctx.model) return;
    const model = `${ctx.model.provider}/${ctx.model.id}`;
    const counts = unsaved.get(model) ?? {calls: 0, failed: 0, fixed: 0};
    unsaved.set(model, counts);
    counts.calls++;
    if (isError) {
      counts.failed++;
      if (path) broken.set(path, (broken.get(path) ?? 0) + 1);
    } else if (path) {
      counts.fixed += broken.get(path) ?? 0;
      broken.delete(path);
    }
  });
  pi.on('turn_end', save); // After each model response, so a killed worker loses little.
  pi.on('agent_settled', () => { broken.clear(); paths.clear(); ran.clear(); });
  pi.on('session_shutdown', save);
}
