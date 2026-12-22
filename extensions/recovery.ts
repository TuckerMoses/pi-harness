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

export default function recovery(pi: ExtensionAPI) {
  pi.on('context', (event, ctx) => {
    if (!pi.getActiveTools().includes('recall') || !event.messages.some(m => m.role === 'compactionSummary')) return;
    const rows = Array.from(folded(ctx), ({id, text}) => `[${id}] ${text}`);
    if (!rows.length) return;
    // The newest unbroken run that fits. Never skip a long message to reach an older one:
    // an old instruction must not appear without the corrections that followed it.
    // It goes with the summary only. The owner's own messages reach the model unmodified.
    let from = rows.length;
    for (let left = 6000; from > 0 && (left -= rows[from - 1].length + 1) >= 0;) from--;
    const short = from === 0, newest = rows.slice(from);
    const note = `${verify}\n\n` + (short ? '' :
      'Earlier user history exceeds the reminder budget. Use recall to verify instructions and corrections.') +
      (newest.length ? `${short ? '' : ` Newest ${newest.length} of ${rows.length} messages:\n`}${caution}\n${newest.join('\n')}` : '');
    return {messages: event.messages.map(m =>
      m.role === 'compactionSummary' ? {...m, summary: m.summary + '\n\n' + note} : m)};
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
