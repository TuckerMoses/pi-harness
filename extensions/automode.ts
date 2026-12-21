// pi-automode's parser, hard denials and two-stage reviewer, behind the existing
// permission system. No second global tool gate, editable project config or logs.
import { AsyncLocalStorage } from 'node:async_hooks';
import type { ExtensionAPI, ExtensionContext, ToolCallEvent } from '@earendil-works/pi-coding-agent';
import { getPermissionsService } from '@service@';
import { buildEffectiveConfigFromSources, defaultClassifyAction, deterministicHardDeny,
  loadedContextFromSystemPromptOptions, serializeClassifierAction } from '@automode@';

const model = 'gpt-6-luna';
const config = buildEffectiveConfigFromSources({inlineSettings: [{autoMode: {
  classifierModel: `openai/${model}`, classifierReasoningLevel: 'low',
}}]});

export default function auto(pi: ExtensionAPI, permissions: (api: ExtensionAPI) => void,
    checkReviewer: (ctx: ExtensionContext, model: string) => void) {
  // An ask may describe just one segment of a compound command. Review the
  // original event, bound to this exact invocation, never its display preview.
  const current = new AsyncLocalStorage<{event: ToolCallEvent; ctx: ExtensionContext}>();
  let instructions = '';
  let enabled = true;
  let generation = 0;
  pi.on('session_start', () => { enabled = true; instructions = ''; generation++; });
  pi.on('session_tree', () => { generation++; instructions = ''; });
  pi.on('before_agent_start', event => { instructions = loadedContextFromSystemPromptOptions(event.systemPromptOptions); });
  pi.registerCommand('automode', {
    description: 'Review Bash and delegation asks with pi-automode (on, off for manual, status)',
    async handler(args, ctx) {
      if (args.trim() === 'off') { enabled = false; generation++; }
      if (args.trim() === 'on') enabled = true;
      const ready = enabled && unregister && ctx.model?.provider === 'openai';
      ctx.ui.notify(ready ? `Auto review: openai/${model}` : 'Manual approvals', 'info');
    },
  });
  let unregister: (() => void) | undefined;
  pi.on('session_shutdown', () => { generation++; unregister?.(); unregister = undefined; });
  pi.events.on('permissions:ready', payload => {
    const id = (payload as {sessionId?: string})?.sessionId;
    if (!id) return;
    const service = getPermissionsService(id);
    if (!service) return;
    unregister?.();
    unregister = service.registerAuthorizer('pi-automode', async ask => {
      const call = current.getStore();
      if (!call || !enabled || ask.forwarding || ask.source !== 'tool_call' || ask.ruleFloor) return {kind: 'defer'};
      const {ctx, event} = call;
      if (ctx.sessionManager.getSessionId() !== id || ask.toolCallId !== event.toolCallId ||
          ask.toolName !== event.toolName || !['bash','subagent'].includes(event.toolName) ||
          ask.accessIntent?.surface !== event.toolName || ctx.model?.provider !== 'openai') return {kind: 'defer'};
      try {
        const started = generation;
        checkReviewer(ctx, `openai/${model}`);
        // Apply Pi's branch, compaction and context edits before transcript extraction.
        const session = ctx.sessionManager;
        const review = {cwd: ctx.cwd, model: ctx.model, modelRegistry: ctx.modelRegistry, signal: ctx.signal,
          sessionManager: {getSessionId: () => id, buildContextEntries: () =>
            session.buildSessionProjection().messages.map(message => ({type: 'message', message}))}};
        const decision = await defaultClassifyAction(review as ExtensionContext, config,
          serializeClassifierAction(event.toolName, event.input), instructions);
        if (started !== generation || !enabled || ctx.signal?.aborted || ctx.sessionManager.getSessionId() !== id)
          return {kind: 'deny'};
        for (const attempt of decision.io?.attempts ?? []) {
          const usage = attempt.response?.usage;
          if (usage) pi.appendUsage({kind: 'automode', provider: 'openai', model, usage});
        }
        if (decision.decision === 'allow') return {kind: 'allow'};
        if (decision.tier === 'hard_deny') return {kind: 'deny', reason: 'Blocked by pi-automode safety policy'};
      } catch { /* Missing/failed review never approves. Keep provider errors private. */ }
      return {kind: 'defer'};
    });
  });
  permissions({...pi, on(name: string, handler: any) {
    if (name !== 'tool_call') return pi.on(name as any, handler);
    pi.on('tool_call', async (event, ctx) => {
      try {
        const reason = deterministicHardDeny(event.toolName, event.input, ctx.cwd);
        if (reason) return {block: true, reason};
        return await current.run({event, ctx}, () => handler(event, ctx));
      } catch { return {block: true, reason: 'Permission checks failed'}; }
    });
  }});
}
