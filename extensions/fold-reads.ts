// Display only. Never replace a tool, edit a session entry or filter provider context.
import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';
import { truncateToWidth } from '@earendil-works/pi-tui';

const inspection = new Set(['read', 'grep', 'find', 'ls']);
type Group = {last: string; reads: number; searches: number; listings: number};
type Message = ReturnType<ExtensionContext['sessionManager']['buildSessionProjection']>['messages'][number];

export default function foldReads(pi: ExtensionAPI) {
  const groups = new Map<string, Group>();
  let group: Group | undefined;
  function observe(m: Message) {
    // Tool-only assistant messages separate sequential inspections. Don't group
    // across prose, another action, failures, images, or a new user turn.
    if (m.role === 'assistant' && m.stopReason === 'toolUse' && m.content.every(p =>
        p.type === 'thinking' || (p.type === 'text' && !p.text.trim()) ||
        (p.type === 'toolCall' && inspection.has(p.name)))) return;
    if (m.role !== 'toolResult' || !inspection.has(m.toolName) || m.isError || m.content.some(p => p.type !== 'text')) {
      group = undefined;
      return;
    }
    group ??= {last: '', reads: 0, searches: 0, listings: 0};
    group.last = m.toolCallId;
    if (m.toolName === 'read') group.reads++;
    else if (m.toolName === 'ls') group.listings++;
    else group.searches++;
    groups.set(m.toolCallId, group);
  }
  function restore(_: unknown, ctx: ExtensionContext) {
    groups.clear();
    group = undefined;
    if (ctx.mode === 'tui') for (const message of ctx.sessionManager.buildSessionProjection().messages) observe(message);
  }
  pi.on('session_start', restore);
  pi.on('session_tree', restore);
  pi.on('session_compact', restore);
  pi.on('message_end', ({message}, ctx) => { if (ctx.mode === 'tui') observe(message); });

  pi.registerToolRenderer((name, next) => {
    const base = next();
    if (!inspection.has(name) || !base?.renderCall || !base.renderResult) return base;
    const call = base.renderCall, result = base.renderResult;
    return {
      renderShell: 'self',
      renderCall(args, theme, ctx) {
        const original = call(args, theme, {...ctx, lastComponent: undefined});
        if (ctx.expanded || ctx.isPartial || ctx.isError) return original;
        return {
          invalidate() { original.invalidate(); },
          render(width) {
            const g = groups.get(ctx.toolCallId);
            if (!g || g.reads + g.searches + g.listings === 1) return original.render(width);
            if (g.last !== ctx.toolCallId) return [];
            const label = [g.reads && `${g.reads} read${g.reads === 1 ? '' : 's'}`,
              g.searches && `${g.searches} search${g.searches === 1 ? '' : 'es'}`,
              g.listings && `${g.listings} listing${g.listings === 1 ? '' : 's'}`].filter(Boolean).join(' · ');
            return [truncateToWidth(theme.fg('muted', `  ${label} · ${ctx.keyText('app.tools.expand')} to expand`), width)];
          },
        };
      },
      renderResult(value, options, theme, ctx) {
        if (ctx.expanded || ctx.isError || ctx.isPartial || value.content.some(p => p.type !== 'text'))
          return result(value, options, theme, {...ctx, lastComponent: undefined});
        return {render: () => [], invalidate() {}};
      },
    };
  });
}
