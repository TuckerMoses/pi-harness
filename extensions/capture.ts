// Filter only the first model exposure. Keep the Pi result (including its error flag),
// not a replacement shell. No workspace index or paths supplied by the model.
import { createHash, randomBytes } from 'node:crypto';
import { constants } from 'node:fs';
import { open } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { basename, join } from 'node:path';
import type { ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { Type } from 'typebox';

const threshold = 16 * 1024;
const maxFile = 16 * 1024 * 1024;
const inspection = ['read', 'grep', 'find', 'ls'];
const digest = (text: string) => createHash('sha256').update(text).digest('hex');

// Pi 1.10.0: content is a tail, structuredContent may omit the middle above
// 1 MiB, and details.fullOutputPath identifies the native mode-0600 spill.
async function spill(path: string) {
  if (!/^pi-bash-[a-f0-9]{16}\.log$/.test(basename(path)) || join(tmpdir(), basename(path)) !== path)
    throw Error('Unexpected Pi spill');
  const file = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK);
  try {
    const stat = await file.stat();
    if (!stat.isFile() || stat.uid !== process.getuid?.() || (stat.mode & 0o077) || stat.size > maxFile)
      throw Error('Not a private, bounded Pi spill');
    const bytes = Buffer.alloc(stat.size);
    if ((await file.read(bytes, 0, bytes.length, 0)).bytesRead !== bytes.length) throw Error('Short read');
    return new TextDecoder().decode(bytes);
  } finally { await file.close(); }
}

function preview(text: string) {
  // Warnings can vastly outnumber errors. Keep a small sample, errors first.
  const failures: string[] = [], warnings: string[] = [];
  let previous = -1;
  for (const m of text.matchAll(/\b(?:fail(?:ed|ure)?|error|fatal|exception|panic|not ok|warning)\b/gi)) {
    const into = m[0].toLowerCase() === 'warning' ? warnings : failures;
    if ((into === warnings && into.length >= 2) || m.index < previous) continue;
    const start = Math.max(m.index - 80, text.lastIndexOf('\n', m.index) + 1);
    const end = text.indexOf('\n', m.index);
    previous = Math.min(m.index + 140, end < 0 ? text.length : end);
    into.push(text.slice(start, previous));
    if (failures.length === 6) break;
  }
  return [text.slice(0, 160), ...failures, ...warnings, text.slice(-480)].join('\n…\n');
}

// One cursor for dense matches and long single lines: a UTF-16 offset into
// the original. No pattern language or interpreted code in search terms.
function page(text: string, terms: string[], offset: number) {
  if (!terms.length) {
    const end = Math.min(text.length, offset + 3072);
    return `@${offset} of ${text.length}; ${end < text.length ? 'next offset=' + end : 'end'}\n${text.slice(offset, end)}`;
  }
  const literals = terms.map(term => term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const pattern = new RegExp(literals.join('|'), 'gi');
  let rows = '', count = 0, next: number | undefined;
  for (const hit of text.matchAll(pattern)) {
    count++;
    if (hit.index < offset || next !== undefined) continue;
    const from = Math.max(hit.index - 100, text.lastIndexOf('\n', hit.index) + 1);
    const newline = text.indexOf('\n', hit.index + hit[0].length);
    const end = Math.min(hit.index + hit[0].length + 180, newline < 0 ? text.length : newline);
    const row = `@${hit.index} ${text.slice(from, end)}\n`;
    if (rows.length + row.length > 3072) next = hit.index;
    else rows += row;
  }
  return `${count} matches total; ${next === undefined ? 'end' : 'next offset=' + next}\n${rows}`;
}

export default function capture(pi: ExtensionAPI) {
  pi.on('tool_result', async event => {
    const bash = event.toolName === 'bash';
    if (event.parentToolCallId || (!bash && !inspection.includes(event.toolName)) ||
        !pi.getActiveTools().includes('output_page') || event.content.length !== 1 || event.content[0].type !== 'text') return;
    const visible = event.content[0].text;
    const details = event.details as Record<string, any> | undefined;
    const shell = bash ? event.structuredContent as {exit_code?: number; output?: string; truncated?: boolean} : undefined;
    // Leave explicit ranges, denials, timeouts, aborts and failed spills alone.
    if (bash ? (!Number.isInteger(shell?.exit_code) || details?.fullOutputError) :
        (event.isError || 'limit' in event.input || 'offset' in event.input)) return;
    const path = bash ? details?.fullOutputPath : undefined;
    if (!path && Buffer.byteLength(visible) <= threshold) return;
    if (bash && !path && (details?.truncation?.truncated || shell?.truncated)) return;
    let text: string;
    try { text = path ? await spill(path) : shell?.output ?? visible; }
    catch { return; } // Pi's own tail, status and path are safer than a false receipt.
    if (Buffer.byteLength(text) <= threshold || text.includes('\0')) return;
    const id = randomBytes(8).toString('hex');
    const status = bash ? `exit ${shell!.exit_code}; combined stdout/stderr` : `${event.toolName} result (Pi limits apply)`;
    const note = `${status}; ${Buffer.byteLength(text)} bytes. Partial preview; output_page id=${id} for search or ranges${path ? ' (temporary)' : ''}.`;
    return {
      content: [{type: 'text', text: `${note}\n${preview(text)}`}],
      details: {...details, harnessOutput: {id, ...(path ? {hash: digest(text)} : {text})}},
      structuredContent: event.structuredContent,
    };
  });
  pi.registerTool({
    name: 'output_page', label: 'Output page',
    description: 'Inspect a preview by id on this branch. Optional case-insensitive literal terms (OR); offset is a zero-based UTF-16 position. Omit terms for surrounding raw text.',
    parameters: Type.Object({
      id: Type.String({pattern: '^[a-f0-9]{16}$'}),
      terms: Type.Optional(Type.Array(Type.String({minLength: 1, maxLength: 120}), {maxItems: 8})),
      offset: Type.Optional(Type.Integer({minimum: 0, maximum: maxFile})),
    }),
    async execute(_id, {id, terms = [], offset = 0}, _signal, _update, ctx) {
      const branch = ctx.sessionManager.getBranch();
      const edited = new Set(branch.flatMap(e => e.type === 'context_edit' ? [e.targetId] : []));
      for (const e of branch) {
        if (e.type !== 'message' || edited.has(e.id) || e.message.role !== 'toolResult') continue;
        const m = e.message, saved = m.details?.harnessOutput;
        if (saved?.id !== id || !pi.getActiveTools().includes(m.toolName)) continue;
        let text = saved.text;
        if (saved.hash && m.toolName === 'bash') {
          try { text = await spill(m.details.fullOutputPath); }
          catch { break; }
          if (digest(text) !== saved.hash) break;
        }
        if (typeof text !== 'string') break;
        return {content: [{type: 'text', text: page(text, terms, offset)}], details: {}};
      }
      throw Error('Output unavailable, expired, edited or changed. Do not infer missing evidence.');
    },
  });
}
