// Experimental, operator opt-in. A boundary can only retire *this* todo's bulky evidence.
// Never rewrite owner instructions, earlier tasks, calls, edits, failures, or reasoning.
import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';
import { Type } from 'typebox';

const tool = 'todo_boundary';
type State = { pending: string[]; completed?: string; evidence?: string };

function lastState(ctx: ExtensionContext): State | undefined {
  const entry = ctx.sessionManager.getBranch().findLast(e => e.type === 'message' &&
    e.message.role === 'toolResult' && e.message.toolName === tool && !e.message.isError);
  if (entry?.type === 'message' && entry.message.role === 'toolResult') return entry.message.details as State;
}

export default function todoCompact(pi: ExtensionAPI) {
  pi.registerTool({
    name: tool, label: 'Task boundary',
    description: 'Start an ordered plan with tasks, or finish its current task by exact name with evidence. Call alone. Finishing shrinks large successful read results for this task; retain decisions, constraints, paths, verification, exceptions and remaining risks in evidence.',
    parameters: Type.Object({
      tasks: Type.Optional(Type.Array(Type.String({minLength: 1, maxLength: 160}), {minItems: 1, maxItems: 32})),
      done: Type.Optional(Type.String()), evidence: Type.Optional(Type.String({minLength: 1, maxLength: 6000})),
    }),
    async execute(_, {tasks, done, evidence}, _signal, _update, ctx) {
      const pending = lastState(ctx)?.pending ?? [];
      let details: State;
      if (tasks && done === undefined && evidence === undefined && !pending.length &&
          tasks.every(t => t.trim()) && new Set(tasks).size === tasks.length) {
        details = {pending: tasks};
      } else if (!tasks && done && done === pending[0] && evidence?.trim()) {
        details = {pending: pending.slice(1), completed: done, evidence};
      } else throw Error('Start one unique ordered plan, or finish the first pending task with evidence: ' + JSON.stringify(pending));
      return {content: [{type: 'text', text: JSON.stringify(details)}], details};
    },
  });
  pi.on('turn_end', event => {
    const [result] = event.toolResults;
    if (event.outcome !== 'completed' || event.entries.length || event.toolResults.length !== 1 ||
        result.toolName !== tool || result.isError || !(result.details as State)?.completed) return;
    const projected = event.context.contextEntries;
    const end = projected.findIndex(p => p.sourceEntry.id === event.toolResultEntryIds[0]);
    if (end < 0) return;
    const span = projected.slice(0, end);
    const start = span.findLastIndex(p => p.messages.some(m => m.role === 'toolResult' && m.toolName === tool && !m.isError));
    if (start < 0) return; // e.g. full compaction swallowed the boundary
    const entries = [];
    for (const {sourceEntry, messages} of span.slice(start + 1)) {
      const [m] = messages;
      if (messages.length !== 1 || m.role !== 'toolResult' || m.isError ||
          !['read', 'grep', 'find', 'ls'].includes(m.toolName) || m.content.some(c => c.type !== 'text')) continue;
      const text = m.content.map(c => c.type === 'text' ? c.text : '').join('\n');
      if (text.length < 4096) continue;
      const card = `[Completed task: ${m.toolName} excerpt. Re-read for current state; original session entry ${sourceEntry.id}.]\n` +
        text.slice(0, 480) + '\n…\n' + text.slice(-320);
      entries.push({type: 'context_edit' as const, targetId: sourceEntry.id,
                    replacement: {content: [{type: 'text' as const, text: card}]}});
    }
    if (entries.length) return {entries};
  });
}
