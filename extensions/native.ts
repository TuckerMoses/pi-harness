// Nix substitutes immutable dependencies. The home, login and transcript are Pi's own.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { getAgentDir, type ExtensionAPI, type ExtensionContext } from '@earendil-works/pi-coding-agent';
import permissions from '@permissions@';
const context: {capture?: string; recovery?: string} = JSON.parse('@context@');

const tag = 'pi-harness:role/v1';
type Role = { role: string; model: string; models: string[]; effort: any; prompt: string; tools: string[]; children: string[] };

export default async function native(pi: ExtensionAPI) {
  // Hash the generated file (including Nix pins), not the mutable Home Manager symlink name.
  const policy = createHash('sha256').update(readFileSync(new URL(import.meta.url))).digest('hex');
  const panes = '@backend@' === 'herdr';
  const child = panes && !!process.env.PI_HERDR_AGENTS_SESSION;
  let ready = false;
  let active: Role | undefined;
  let blocked = '';
  let loaded = false;
  let startup: any;
  pi.registerFlag('role', { type: 'string', description: 'Select a managed role before the first prompt' });

  function stop(ctx: ExtensionContext, reason: string) {
    active = undefined;
    blocked = 'Role blocked: ' + reason;
    pi.setActiveTools([]);
    ctx.ui.setStatus(tag, 'Role blocked');
    ctx.ui.notify(blocked, 'error');
    if (!ctx.hasUI) console.error(blocked);
  }

  // Register only on the first lead assignment. That assignment can happen *after*
  // session_start, so deliver the current startup to the new listeners exactly once.
  async function delegation(ctx: ExtensionContext) {
    if (loaded) return;
    if (panes && (!process.env.HERDR_PANE_ID || process.env.HERDR_ENV !== '1')) throw Error('Lead requires Herdr');
    const { default: register } = await import('@delegate@');
    const pending: any[] = [];
    await register({ ...pi, on(event: string, handler: any) {
      if (event === 'session_start') pending.push(handler);
      return pi.on(event as any, handler);
    } });
    for (const start of pending) await start(startup, ctx);
    loaded = true;
  }

  async function choose(ctx: ExtensionContext, role: string, text = '', save = true) {
    try {
      if (getAgentDir() !== join(homedir(), '.pi/agent')) throw Error('Expected the default Pi home');
      if (!ready) throw Error('Permission extension unavailable');
      if (child && (!role || role !== process.env.PI_SUBAGENT_AGENT ||
          ctx.sessionManager.getSessionFile() !== process.env.PI_HERDR_AGENTS_SESSION)) throw Error('Wrong worker identity');
      const result = JSON.parse(execFileSync('@lookup@', [], {
        cwd: ctx.cwd, input: JSON.stringify({role, text, panes, child}), encoding: 'utf8', timeout: 5000,
      }));
      if (result.error) throw Error(result.error);
      const spec: Role = result;
      if (!child) {
        if (context.recovery) spec.tools.push('recall');
        if (context.capture && spec.tools.includes('bash')) spec.tools.push('output_page');
      }
      for (const id of spec.models) {
        const [provider, modelId] = id.split('/');
        const model = ctx.modelRegistry.find(provider, modelId);
        if (!model || provider !== 'openai' || !ctx.modelRegistry.isUsingOAuth(model))
          throw Error('Missing catalog model or subscription login: ' + id);
      }
      const [provider, id] = spec.model.split('/');
      if (!(await pi.setModel(ctx.modelRegistry.find(provider, id)!))) throw Error('Cannot select ' + spec.model);
      pi.setThinkingLevel(spec.effort);
      if (spec.role === 'orchestrator') await delegation(ctx);
      else if (loaded) throw Error('Restart Pi to unload delegation before changing roles');
      pi.setActiveTools(spec.tools);
      const actual = pi.getActiveTools();
      if (actual.some(name => !spec.tools.includes(name)) || spec.tools.some(name =>
        !actual.includes(name) && name !== 'bg_wait'))
        throw Error('Unavailable or unexpected tools: ' + actual.join(', '));
      if (save) pi.appendEntry(tag, {role: spec.role, requested: role, policy, cwd: ctx.cwd, child});
      active = spec;
      ctx.ui.setStatus(tag, `${spec.role} · ${id} · ${spec.effort}`);
    } catch (error) { stop(ctx, String(error)); }
  }

  async function restore(ctx: ExtensionContext) {
    active = undefined;
    blocked = '';
    pi.setActiveTools([]);
    const branch = ctx.sessionManager.getBranch();
    const marker = branch.findLast(e => e.type === 'custom' && e.customType === tag);
    const requested = pi.getFlag('role');
    if (marker?.type === 'custom') {
      const saved = marker.data as any;
      if (!saved?.role || saved.child !== child || saved.policy !== policy || saved.cwd !== ctx.cwd || (requested && requested !== saved.role && requested !== saved.requested))
        return stop(ctx, 'Role, policy or workspace changed. Start a new session.');
      await choose(ctx, saved.role, '', false);
    } else if (branch.some(e => e.type === 'message')) {
      stop(ctx, 'No managed role in this history. Start a new session.');
    } else if (child) await choose(ctx, process.env.PI_SUBAGENT_AGENT || '');
    else if (requested) await choose(ctx, String(requested));
    else ctx.ui.setStatus(tag, 'Role: auto');
  }

  pi.on('session_start', async (event, ctx) => { startup = event; await restore(ctx); });
  pi.on('session_tree', async (_, ctx) => { await restore(ctx); });
  pi.registerCommand('role', {
    description: 'Show the current role or choose one before the first prompt',
    async handler(args, ctx) {
      if (blocked || active || !args.trim()) return ctx.ui.notify(blocked || active?.role || 'auto', 'info');
      await choose(ctx, args.trim());
    },
  });
  pi.on('input', async (event, ctx) => {
    if (!active && !blocked) await choose(ctx, '', event.text);
    if (!active) return {action: 'handled'};
    if (`${ctx.model?.provider}/${ctx.model?.id}` !== active.model || pi.getThinkingLevel() !== active.effort) {
      stop(ctx, 'Model or effort changed; resume the saved role before continuing.');
      return {action: 'handled'};
    }
    pi.setActiveTools(active.tools);
    return {action: 'continue'};
  });
  pi.on('before_agent_start', ({ systemPromptOptions }) => {
    if (active) systemPromptOptions.sections.managed_role = active.prompt;
  });
  pi.on('tool_call', (event) => {
    if (!active?.tools.includes(event.toolName)) return {block: true, reason: 'Outside managed role'};
    if (event.toolName === 'subagent') {
      const input = event.input as any;
      const keys = panes ? ['agent', 'name', 'task'] : ['agent', 'task', 'async'];
      if (!active.children.includes(input.agent) || !input.task || (panes && !input.name) ||
          Object.keys(input).some(key => !keys.includes(key)))
        return {block: true, reason: 'Use a named worker and only these fields: ' + keys.join(', ')};
    }
  });
  permissions(pi);
  if (!child) {
    if (context.recovery) (await import(context.recovery)).default(pi);
    if (context.capture) (await import(context.capture)).default(pi);
  }
  ready = true;
}
