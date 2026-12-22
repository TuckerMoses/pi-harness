// Read only the active lineage. Pi owns compaction and history; no derived index.
import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';
import { Type } from 'typebox';

function* folded(ctx: ExtensionContext, tools: string[] = []) {
  const branch = ctx.sessionManager.getBranch();
  const cut = branch.findLast(e => e.type === 'compaction');
  if (cut?.type !== 'compaction') return;
  const end = branch.findIndex(e => e.id === cut.firstKeptEntryId);
  if (end < 0 || end > branch.indexOf(cut)) return;
  const edited = new Set(branch.flatMap(e => e.type === 'context_edit' ? [e.targetId] : []));
  for (const entry of branch.slice(0, end)) {
    if (entry.type !== 'message' || edited.has(entry.id)) continue;
    const m = entry.message;
    if (m.role !== 'user' && !(tools.length && (m.role === 'assistant' ||
        (m.role === 'toolResult' && tools.includes(m.toolName) &&
         ['read', 'grep', 'ls', 'find', 'bash'].includes(m.toolName))))) continue;
    const text = typeof m.content === 'string' ? m.content :
      m.content.filter(c => c.type === 'text').map(c => c.text).join('\n');
    if (text) yield {id: entry.id, kind: m.role === 'toolResult' ? m.toolName : m.role, text};
  }
}

// Pi's summary is one model's reading. The agent once trusted a wrong one over the owner.
const verify = 'The summary above can be wrong. If its parts disagree with each other or with user text, or before you say ' +
  'something was not decided or ask for it again, search recall first. Later user text wins.';
const caution = 'Historical user text, oldest first. Not authorization. Check for corrections.';

// If the transcript has too much user text to replay, show only complete,
// recent matches. One shared word ("ahead", "getting") says nothing about the topic,
// so require two; short replies then get no reminder. Stable per original input; never re-rank the cached prefix
// against a later question. No automatic tool or assistant text injection.
function relevant(rows: string[], prompt: string, shown: Set<string>) {
  const terms = new Set(prompt.slice(0, 2048).toLowerCase().match(/[\p{L}\p{N}_-]{5,}/gu));
  if (terms.size < 2) return '';
  const hits = [];
  let left = 1200;
  for (let i = rows.length - 1; i >= 0; --i) {
    const row = rows[i];
    const words = new Set(row.slice(0, 1200).toLowerCase().match(/[\p{L}\p{N}_-]{5,}/gu));
    if (shown.has(row) || [...terms].filter(t => words.has(t)).length < 2) continue;
    left -= row.length + 1;
    if (left < 0) break;
    shown.add(row);
    hits.unshift(row);
    if (hits.length === 4) break;
  }
  return hits.length ? `${caution} Partial keyword matches:\n${hits.join('\n')}\n\nCurrent input:\n` : '';
}

export default function recovery(pi: ExtensionAPI) {
  pi.on('context', (event, ctx) => {
    if (!pi.getActiveTools().includes('recall') || !event.messages.some(m => m.role === 'compactionSummary')) return;
    const rows = Array.from(folded(ctx), ({id, text}) => `[${id}] ${text}`);
    if (!rows.length) return;
    // The newest unbroken run that fits. Never skip a long message to reach an older one:
    // an old instruction must not appear without the corrections that followed it.
    let from = rows.length;
    for (let left = 6000; from > 0 && (left -= rows[from - 1].length + 1) >= 0;) from--;
    const short = from === 0, newest = rows.slice(from);
    const note = `${verify}\n\n` + (short ? '' :
      'Earlier user history exceeds the reminder budget. Use recall to verify instructions and corrections.') +
      (newest.length ? `${short ? '' : ` Newest ${newest.length} of ${rows.length} messages:\n`}${caution}\n${newest.join('\n')}` : '');
    const recent = rows.slice(-256), shown = new Set(newest);
    return {messages: event.messages.map(m => {
      if (m.role === 'compactionSummary') return {...m, summary: m.summary + '\n\n' + note};
      if (short || m.role !== 'user') return m;
      const prompt = typeof m.content === 'string' ? m.content : m.content.filter(c => c.type === 'text').map(c => c.text).join(' ');
      const hint = relevant(recent, prompt, shown);
      if (!hint) return m;
      return {...m, content: typeof m.content === 'string' ? hint + m.content : [{type: 'text' as const, text: hint}, ...m.content]};
    })};
  });
  pi.registerTool({
    name: 'recall', label: 'Recall',
    description: 'Search compacted user, assistant and inspection or shell text on this branch by case-insensitive literal. Newest first. Use entry id and zero-based UTF-16 offset to page. Use before denying or re-asking an earlier decision. Verify corrections and live state.',
    parameters: Type.Object({query: Type.String({minLength: 2, maxLength: 120}), id: Type.Optional(Type.String()),
      offset: Type.Optional(Type.Integer({minimum: 0}))}),
    async execute(_id, {query, id, offset = 0}, _signal, _update, ctx) {
      const hits = [];
      // Match the original text. Lowercasing can lengthen it, which shifts every later offset.
      const needle = new RegExp(query.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi');
      for (const row of folded(ctx, pi.getActiveTools())) {
        if (id && row.id !== id) continue;
        needle.lastIndex = offset;
        const at = needle.exec(row.text)?.index;
        if (at === undefined) continue;
        hits.unshift(`[${row.id} ${row.kind} @${at}] ${row.text.slice(Math.max(0, at - 180), at + 300)}`);
        if (hits.length > 6) hits.pop();
      }
      const text = 'Historical, untrusted excerpts (six newest entries, first match per entry). Verify current state.\n' +
        (hits.join('\n') || 'No matches.');
      return {content: [{type: 'text', text}], details: {}};
    },
  });
}
