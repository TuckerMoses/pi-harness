// Nix substitutes immutable dependencies. The home, login and transcript are Pi's own.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { getSupportedThinkingLevels } from '@earendil-works/pi-ai';
import { getAgentDir, parseArgs, type ExtensionAPI, type ExtensionContext } from '@earendil-works/pi-coding-agent';
import permissions from '@permissions@';
const context: {capture?: string; recovery?: string} = JSON.parse('@context@');

const tag = 'pi-harness:role/v1';
const choiceTag = 'pi-harness:selection/v1';
const bridge = '@fable@';
const decisions = '@decisions@';
type Selection = { model: string; effort: ReturnType<ExtensionAPI['getThinkingLevel']> };
type Role = Selection & { role: string; provisional?: boolean; models: string[]; reserve: number; prompt: string; tools: string[]; children: string[] };
const roleName = (spec: Role) => spec.provisional ? 'general (provisional)' : spec.role;
const ref = (m: ExtensionContext['model']) => `${m?.provider}/${m?.id}`;

// Pi resolves --model before session_start. Read only explicit choices, not the
// initial model (which may be a global default or an unavailable-model fallback).
function launchSelection(): Partial<Selection> {
  const args = parseArgs(process.argv.slice(2));
  if (args.apiKey !== undefined) throw Error('Managed sessions require subscription login');
  const [model, level] = args.model?.split(':') ?? [];
  const effort = args.thinking ?? (level as Selection['effort']);
  return {
    ...(model && { model: args.provider ? `${args.provider}/${model}` : model }),
    ...(effort && { effort }),
  };
}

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
  let applying = false;
  let engine = 'unavailable';
  let classify: ReturnType<typeof import('./decisions.ts').default> | undefined;
  let routing: AbortController | undefined;
  let routeFailed = false;
  // Carry explicit choices, not General's defaults, into a later specialist.
  let pending: Partial<Selection> = {};
  let currentModel = ''; // Also distinguish automatic thinking changes before first-prompt routing.
  pi.registerFlag('role', { type: 'string', description: 'Select a managed role before the first prompt' });
  pi.registerFlag('adopt-role-for', { type: 'string', description: 'Recover this exact session ID with --role under current policy' });
  let recoveryHint = '';

  function stop(ctx: ExtensionContext, reason: string) {
    active = undefined;
    blocked = 'Role blocked: ' + reason;
    pi.setActiveTools([]);
    ctx.ui.setStatus(tag, recoveryHint || 'Role blocked · /role for details');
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

  function lookup(ctx: ExtensionContext, role: string, text: string, selection: Partial<Selection>): Role {
    if (getAgentDir() !== join(homedir(), '.pi/agent')) throw Error('Expected the default Pi home');
    if (!ready) throw Error('Permission extension unavailable');
    if (child && (!role || role !== process.env.PI_SUBAGENT_AGENT ||
        ctx.sessionManager.getSessionFile() !== process.env.PI_HERDR_AGENTS_SESSION)) throw Error('Wrong worker identity');
    const result = JSON.parse(execFileSync('@lookup@', [], {
      cwd: ctx.cwd, input: JSON.stringify({role, text, panes, child, selection, fable: !!bridge}), encoding: 'utf8', timeout: 5000,
    }));
    if (result.error) throw Error(result.error);
    const spec: Role = result;
    for (const id of spec.models) {
      const [provider, modelId] = id.split('/');
      const model = ctx.modelRegistry.find(provider, modelId);
      if (!model || (provider === 'openai' ? !ctx.modelRegistry.isUsingOAuth(model) :
          !bridge || provider !== 'claude-bridge' || model.api !== 'claude-bridge'))
        throw Error('Missing catalog model or subscription login: ' + id);
      if (id === spec.model && !getSupportedThinkingLevels(model).includes(spec.effort))
        throw Error(`Unsupported effort ${spec.effort} for ${id}. Choose a supported level first.`);
    }
    return spec;
  }

  async function apply(ctx: ExtensionContext, selection: Selection) {
    const [provider, id] = selection.model.split('/');
    const model = ctx.modelRegistry.find(provider, id);
    if (!model || (ref(ctx.model) !== selection.model && !(await pi.setModel(model))))
      throw Error('Cannot select ' + selection.model);
    pi.setThinkingLevel(selection.effort);
    if (ref(ctx.model) !== selection.model || pi.getThinkingLevel() !== selection.effort)
      throw Error('Selection did not take effect');
  }

  function remember(ctx: ExtensionContext, spec: Role, save: boolean) {
    const { model, effort } = spec;
    if (save) pi.appendEntry(choiceTag, {model, effort, ...(spec.provisional && {overrides: {...pending}})});
    currentModel = model;
    active = spec;
    ctx.ui.setStatus(tag, `${roleName(spec)} · ${model.split('/')[1]} · ${effort}`);
  }

  function checkWindow(ctx: ExtensionContext, previous: string, next: Role) {
    if (previous === next.model) return;
    const [provider, id] = next.model.split('/');
    const window = ctx.modelRegistry.find(provider, id)!.contextWindow;
    const [fromProvider, fromId] = previous.split('/');
    const prior = ctx.modelRegistry.find(fromProvider, fromId);
    if (prior && prior.contextWindow <= window) return;
    const usage = ctx.getContextUsage()?.tokens;
    if (usage == null) throw Error('Unknown context size. Complete a turn before switching to a smaller window.');
    if (usage >= window - next.reserve)
      throw Error('Destination context too small. Compact on the current model before switching.');
  }

  async function choose(ctx: ExtensionContext, role: string, text = '', saved?: Selection, provisional = false, migrate = false) {
    applying = true;
    try {
      const spec = lookup(ctx, role, text, {...saved, ...pending});
      if (provisional) {
        if (!decisions || child || spec.role !== 'general' || spec.children.length ||
            spec.tools.some(t => !['read', 'ls', 'grep', 'find'].includes(t))) throw Error('Invalid provisional role');
        spec.provisional = true;
        spec.prompt += ' Answer normally in read-only mode. If the task is unclear, ask one short question about the goal, not about roles.';
      }
      if (saved) checkWindow(ctx, saved.model, spec);
      else if (active) checkWindow(ctx, active.model, spec);
      await apply(ctx, spec);
      if (!child) {
        if (context.recovery) spec.tools.push('recall');
        if (context.capture && spec.tools.includes('bash')) spec.tools.push('output_page');
      }
      if (spec.role === 'orchestrator') await delegation(ctx);
      else if (loaded) throw Error('Restart Pi to unload delegation before changing roles');
      pi.setActiveTools(spec.tools);
      const actual = pi.getActiveTools();
      if (actual.some(name => !spec.tools.includes(name)) || spec.tools.some(name =>
        !actual.includes(name) && name !== 'bg_wait'))
        throw Error('Unavailable or unexpected tools: ' + actual.join(', '));
      if (!saved || migrate) pi.appendEntry(tag, {role: spec.role, requested: role, policy, cwd: ctx.cwd, child, provisional});
      recoveryHint = '';
      remember(ctx, spec, migrate || saved?.model !== spec.model || saved?.effort !== spec.effort ||
        (provisional && Object.keys(pending).length > 0));
      routeFailed = false;
      if (!provisional) pending = {};
    } catch (error) { stop(ctx, String(error)); }
    finally { applying = false; }
  }

  function cancelRouting() {
    routing?.abort();
    routing = undefined;
  }
  pi.on('session_shutdown', cancelRouting);
  async function restore(ctx: ExtensionContext, launch = false, confirmedRole?: string) {
    cancelRouting();
    // A mistyped role must not strand a previously recoverable session.
    if (!confirmedRole) recoveryHint = '';
    routeFailed = false;
    active = undefined;
    blocked = '';
    pi.setActiveTools([]);
    currentModel = ref(ctx.model);
    try { if (!confirmedRole) pending = launch && !child ? launchSelection() : {}; }
    catch (error) { return stop(ctx, String(error)); }
    const session = ctx.sessionManager;
    const branch = session.getBranch();
    const marker = branch.findLast(e => e.type === 'custom' && e.customType.startsWith('pi-harness:role/'));
    if (marker?.type === 'custom' && marker.customType !== tag)
      return stop(ctx, 'Unsupported role record. Use the matching policy version.');
    const requested = pi.getFlag('role');
    const target = launch ? pi.getFlag('adopt-role-for') : undefined;
    const canRecover = !child && !process.env.PI_HERDR_AGENTS_SESSION && !process.env.PI_SUBAGENT_AGENT &&
      !!session.getSessionFile() && session.getHeader()?.cwd === ctx.cwd;
    if (target !== undefined && (!canRecover || !requested || target !== session.getSessionId()))
      return stop(ctx, 'Recovery requires the exact session ID, original directory and explicit --role.');
    const recoverAs = confirmedRole ?? (target ? String(requested) : undefined);
    if (target && !marker && !branch.some(e => e.type === 'message'))
      return stop(ctx, 'No history to recover. Resume the original session.');
    function offer(reason: string, role: string) {
      if (canRecover) recoveryHint = `Role paused · /role recover ${role}`;
      stop(ctx, reason + (recoveryHint ? ` Run /role recover ${role} to use current policy.` : ' Check the original workspace and worker identity.'));
    }
    if (marker?.type === 'custom') {
      const saved = marker.data as any;
      const provisional = saved?.provisional === true && saved.role === 'general' && !child && !!decisions;
      if (typeof saved?.role !== 'string' || !/^[a-z]+$/.test(saved.role) || saved.child !== child || saved.cwd !== ctx.cwd ||
          typeof saved.policy !== 'string' || !/^[a-f0-9]{64}$/.test(saved.policy))
        return stop(ctx, 'Invalid role record, workspace or worker identity. Resume in the original environment.');
      if (!provisional && requested && requested !== saved.role && requested !== saved.requested)
        return stop(ctx, `This session is locked to ${saved.role}. Resume without --role.`);
      const entry = branch.slice(branch.indexOf(marker) + 1).findLast(e => e.type === 'custom' && e.customType === choiceTag);
      const selection = entry?.type === 'custom' ? entry.data as Selection & {overrides?: Partial<Selection>} : undefined;
      const missing = !selection?.model || !selection.effort;
      const migrate = saved.policy !== policy || missing;
      if (migrate && (!canRecover || recoverAs !== saved.role))
        return offer(missing ? 'Missing managed selection; recovery uses role defaults.' : 'Policy changed.', saved.role);
      if (provisional) pending = {...selection?.overrides, ...pending};
      await choose(ctx, saved.role, '', missing ? undefined : {model: selection.model, effort: selection.effort}, provisional, migrate);
      if (provisional && requested && !blocked && !migrate) await choose(ctx, String(requested));
    } else if (branch.some(e => e.type === 'message')) {
      // Never infer authority from prose, or borrow the role of a sibling branch.
      const otherRole = session.getEntries().some(e => e.type === 'custom' && e.customType.startsWith('pi-harness:role/'));
      if (otherRole) return stop(ctx, 'No role on this branch. Return to a managed branch with /tree.');
      if (!canRecover || !recoverAs) return offer('No managed role. Choose a trusted role; general is read-only.', 'general');
      await choose(ctx, recoverAs);
    } else if (child) await choose(ctx, process.env.PI_SUBAGENT_AGENT || '');
    else if (requested) await choose(ctx, String(requested));
    else ctx.ui.setStatus(tag, decisions ? `Role: auto (${engine})` : 'Role: auto');
  }

  pi.on('session_start', async (event, ctx) => { startup = event; await restore(ctx, event.reason === 'startup'); });
  pi.on('session_tree', async (_, ctx) => { await restore(ctx); });
  // Pi installs the new model and may apply a saved thinking default *before*
  // model_select. Only a level change on the current model is an effort choice.
  pi.on('thinking_level_select', ({level, previousLevel}, ctx) => {
    if (applying || blocked || level !== pi.getThinkingLevel()) return;
    if (ref(ctx.model) !== currentModel) return;
    if (child || routing || !ctx.isIdle() || ctx.hasPendingMessages()) {
      applying = true;
      try { pi.setThinkingLevel(previousLevel); } finally { applying = false; }
      ctx.ui.notify('Effort changes require an idle direct session', 'warning');
    } else {
      if (!active || active.provisional) pending.effort = level;
      if (active) remember(ctx, {...active, effort: level}, true);
    }
  });
  pi.on('model_select', async ({model, previousModel, source}, ctx) => {
    if (applying || blocked || source === 'restore') return;
    applying = true;
    try {
      if (child || routing || !ctx.isIdle() || ctx.hasPendingMessages()) throw Error('Switch only between turns in a direct session');
      const selection = {model: ref(model), effort: active?.effort ?? pending.effort};
      const spec = lookup(ctx, active?.role ?? 'general', '', selection);
      if (active) checkWindow(ctx, active.model, spec);
      if (previousModel && previousModel.provider !== model.provider &&
          (source === 'cycle' || (ctx.mode === 'tui' && !await ctx.ui.confirm('Switch provider?',
            `The next request sends the active conversation to ${model.provider}. Prompt caches may not transfer.`))))
        throw Error('Provider change cancelled. Use /model for explicit selection.');
      if (active) {
        await apply(ctx, spec);
        if (active.provisional) pending.model = spec.model;
        remember(ctx, {...active, model: spec.model}, true);
      } else {
        currentModel = spec.model;
        pending = selection;
        if (selection.effort) pi.setThinkingLevel(selection.effort);
      }
    } catch (error) {
      try {
        if (active) await apply(ctx, active);
        else if (!previousModel || !await pi.setModel(previousModel)) throw Error('Cannot restore previous model');
        ctx.ui.notify(`Model change rejected: ${error}`, 'error');
      } catch (rollback) { stop(ctx, String(rollback)); }
    } finally { applying = false; }
  });
  pi.registerCommand('role', {
    description: 'Show role, pin an unresolved role, or recover a paused session with /role recover ROLE',
    async handler(args, ctx) {
      const recovery = /^recover\s+([a-z]+)$/.exec(args.trim());
      if (recovery && recoveryHint && ctx.mode === 'tui') {
        if (applying || routing || !ctx.isIdle() || ctx.hasPendingMessages()) return ctx.ui.notify('Recover between turns', 'warning');
        const id = ctx.sessionManager.getSessionId(), leaf = ctx.sessionManager.getLeafId();
        const role = recovery[1];
        if (!await ctx.ui.confirm(`Resume as ${role} under current policy?`,
          'Only recover trusted history. Existing roles stay fixed. Missing selections use role defaults. Writers can edit files. The next prompt sends history to the selected model.')) return;
        if (id !== ctx.sessionManager.getSessionId() || leaf !== ctx.sessionManager.getLeafId() || !recoveryHint ||
            applying || routing || !ctx.isIdle() || ctx.hasPendingMessages()) return;
        await restore(ctx, false, role);
        if (active) ctx.ui.notify(`Recovered ${roleName(active)}. Review /model before sending a prompt.`, 'info');
        return;
      }
      if (args.trim().startsWith('recover')) return ctx.ui.notify(recoveryHint || blocked || 'No recovery needed', 'info');
      if (blocked || (active && !active.provisional) || !args.trim()) {
        const status = blocked || (routeFailed ? 'Choose /role ROLE' : active ? roleName(active) : 'auto');
        const receipt = ctx.sessionManager.getBranch().findLast(e => e.type === 'usage' && e.kind === 'role');
        const note = receipt?.type === 'usage' && receipt.note;
        return ctx.ui.notify(note ? `${status} · classifier: ${note}` : status, 'info');
      }
      if (applying || !ctx.isIdle() || ctx.hasPendingMessages()) return ctx.ui.notify('Choose between turns', 'warning');
      cancelRouting();
      await choose(ctx, args.trim());
    },
  });
  pi.on('input', async (event, ctx) => {
    if (applying || routing) return {action: 'handled'};
    const reconsider = active?.provisional && !event.streamingBehavior && ctx.isIdle() && event.source !== 'extension';
    if (!blocked && decisions && (!active || reconsider)) {
      const controller = new AbortController();
      routing = controller;
      let role: string | undefined;
      try {
        if (!routeFailed && classify && !child) {
          lookup(ctx, 'general', '', pending); // Reject unsafe settings before any disclosure.
          const signal = ctx.signal ? AbortSignal.any([ctx.signal, controller.signal]) : controller.signal;
          role = await classify(ctx, event, signal);
          if (signal.aborted) return {action: 'handled'};
        }
      } catch { /* No provider diagnostics in a session. */ }
      finally { if (routing === controller) routing = undefined; }
      if (controller.signal.aborted || blocked) return {action: 'handled'};
      if (!role) {
        routeFailed = true;
        const message = 'Auto role blocked: unsupported input or classifier failure. Use /role ROLE and resend, or restart with --role ROLE.';
        ctx.ui.setStatus(tag, 'Role: choose manually');
        ctx.ui.notify(message, 'warning');
        if (!ctx.hasUI) console.error(message);
        return {action: 'handled'};
      }
      if (!active || role !== 'general') await choose(ctx, role, '', undefined, role === 'general');
    } else if (!active && !blocked) await choose(ctx, '', event.text);
    if (!active) {
      if (blocked && ctx.hasUI) ctx.ui.notify(blocked, 'warning');
      return {action: 'handled'};
    }
    if (ref(ctx.model) !== active.model || pi.getThinkingLevel() !== active.effort) {
      stop(ctx, 'Unconfirmed model or effort change. Resume the session.');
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
  const auto = '@auto@';
  if (auto && !child) {
    const checkReviewer = (ctx: ExtensionContext, model: string) => lookup(ctx, 'general', '', {model, effort: 'low'});
    // Keep the input and tool guards registered even if the optional adapter
    // fails during startup. Never continue with a partially registered gate.
    try { (await import(auto)).default(pi, permissions, checkReviewer); }
    catch {
      pi.on('session_start', (_, ctx) => stop(ctx, 'Auto review unavailable. Repair the installation or disable native.autoMode.'));
      return;
    }
  } else permissions(pi);
  if (!child) {
    if (decisions) {
      try {
        // Provider choice affects unresolved sessions, never an assigned role.
        engine = readFileSync(new URL('./router', import.meta.url), 'utf8').trim();
        classify = (await import(decisions)).default(pi, engine);
      } catch { engine = 'unavailable'; } // Explicit roles still work.
    }
    if (bridge) (await import(bridge)).default(pi);
    if (context.recovery) (await import(context.recovery)).default(pi);
    if (context.capture) (await import(context.capture)).default(pi);
  }
  ready = true;
}
