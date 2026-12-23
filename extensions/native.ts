// Nix substitutes immutable dependencies. The home, login and transcript are Pi's own.
import { execFile, execFileSync } from 'node:child_process';
import { promisify } from 'node:util';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { getSupportedThinkingLevels } from '@earendil-works/pi-ai';
import { estimateTokens, getAgentDir, parseArgs, type ExtensionAPI, type ExtensionContext } from '@earendil-works/pi-coding-agent';
import permissions from '@permissions@';
import edits, { editTotals } from '@edits@/extensions/edits.ts';
import workers from '@edits@/extensions/workers.ts';
const context: {capture?: string; recovery?: string; todo?: string; memory?: string} = JSON.parse('@context@');

const tag = 'pi-harness:role/v1';
const choiceTag = 'pi-harness:selection/v1';
const bridge = '@fable@';
const decisions = '@decisions@';
const bench = '@bench@';
const web: {provider: string; roles: string[]; tools: string[]} | null = JSON.parse('@webRules@');
const reviewClaude = '@reviewClaude@' === 'true';
const choices: {roles: string[]; catalog: Record<string, string>} = JSON.parse('@choices@');
const models = Object.keys(choices.catalog);
// Advice for one model, keyed by short name. Never part of a role's tools or permissions.
const registry = JSON.parse(readFileSync('@edits@/lib/profiles.json', 'utf8'));
const notes: Record<string, string> = registry.modelNotes ?? {};
const control: string[] = registry.workerControls; // The Lead's tools for running workers.
const efforts = ['low', 'medium', 'high', 'xhigh'];
type Selection = { model: string; effort: ReturnType<ExtensionAPI['getThinkingLevel']> };
type Role = Selection & { role: string; provisional?: boolean; models: string[]; reserve: number; prompt: string; tools: string[]; children: string[] };
const roleName = (spec: Role) => spec.provisional ? 'general (provisional)' : spec.role;
// The delegation package picks the same way: a Core terminal (the Herdr app), else a classic pane.
const hosted = () => process.env.HC_TERMINAL_ID ? !!(process.env.HC_TERMINAL_SOCKET || process.env.HC_SOCKET) :
  process.env.HERDR_ENV === '1' && !!process.env.HERDR_PANE_ID;
const ref = (m: ExtensionContext['model']) => `${m?.provider}/${m?.id}`;

// Pi resolves --model before session_start. Read only explicit choices, not the
// initial model (which may be a global default or an unavailable-model fallback).
function launchSelection(): Partial<Selection> {
  const args = parseArgs(process.argv.slice(2));
  const [model, level] = args.model?.split(':') ?? [];
  const effort = args.thinking ?? (level as Selection['effort']);
  return {
    ...(model && { model: args.provider ? `${args.provider}/${model}` : model }),
    ...(effort && { effort }),
  };
}

export default async function native(pi: ExtensionAPI) {
  const panes = '@backend@' === 'herdr';
  const expanded = '@expanded@' === 'true';
  // Fingerprint what a session may do, not the build: an upgrade that leaves permissions
  // alone resumes by itself. Raise the number if the *meaning* of this input changes.
  let policy = '', online = '', leading = ''; // Online: for the roles that can use the web. Leading: for the Lead.
  try {
    const rules = readFileSync(join(getAgentDir(), 'extensions/pi-permission-system/config.json'), 'utf8');
    // Leave out tools the role cannot call, so adding them changes nothing for its sessions.
    const digest = (hidden: string[], ...extra: string[]) => {
      const shared = JSON.parse(rules);
      const names = hidden.filter(name => name in shared.permission);
      for (const name of names) delete shared.permission[name];
      return createHash('sha256').update(JSON.stringify([2, '@grants@', panes, expanded, reviewClaude,
        names.length ? JSON.stringify(shared) : rules, ...extra])).digest('hex');
    };
    if (web) online = digest(control, web.provider);
    leading = digest(web?.tools ?? []);
    policy = digest([...control, ...web?.tools ?? []]);
  } catch { /* policyRequest blocks every role without it. */ }
  const policyFor = (role: string) => web?.roles.includes(role) ? online : role === 'orchestrator' ? leading : policy;
  const child = panes && !!process.env.PI_HERDR_AGENTS_SESSION;
  // Credentials are process-scoped, unlike a requested starting model. Remember
  // the rejection, never the credential, across new/switch/tree and recovery.
  const rejectedLaunch = parseArgs(process.argv.slice(2)).apiKey !== undefined;
  let ready = false;
  let active: Role | undefined;
  let blocked = '';
  const auto = '@auto@';
  const sandbox = '@sandbox@';
  // A check runs outside the sandbox and only if auto review would call it routine, so it needs both facts.
  const checks = panes && auto && !sandbox ? '@checks@' : '';
  let routine: ((command: string, ctx: ExtensionContext) => Promise<boolean>) | undefined;
  const team = panes && !child ? workers(pi, policyFor, checks,
    async (command, ctx) => !!await routine?.(command, ctx)) : undefined;
  let loaded = false;
  let connected = false;
  let startup: any;
  let starting = false; // From the launch of this process to its first turn.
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

  // Nobody watches a worker: tell its Lead why it ends, through the package's exit file, and exit.
  function leave(ctx: ExtensionContext, reason: string) {
    const file = process.env.PI_SUBAGENT_SESSION;
    if (!panes || !file || file !== ctx.sessionManager.getSessionFile()) return;
    ctx.shutdown(); // Ends Pi later, but also if the file cannot be written.
    writeFileSync(file + '.exit', JSON.stringify({type: 'error', errorMessage: reason, stopReason: 'error'}));
  }

  function stop(ctx: ExtensionContext, reason: string) {
    active = undefined;
    blocked = 'Role blocked: ' + reason;
    pi.setActiveTools([]);
    ctx.ui.setStatus(tag, recoveryHint || 'Role blocked · /role for details');
    ctx.ui.notify(blocked, 'error');
    if (!ctx.hasUI) console.error(blocked);
    if (starting) leave(ctx, blocked);
  }

  // A provider's own words can name the account, so the Lead gets only the kind of failure. Ours, from nix/bridge.nix, are safe.
  const failure = (text: string) => text.startsWith('Claude stopped: ') ? text : `The model request failed (${
    /\bflagged\b|content.?(?:policy|filter)|cybersecurity/i.test(text) ? 'refused by the provider\'s content filter' :
    /usage.?limit|rate.?limit|quota|\b429\b/i.test(text) ? 'usage or rate limit' : /\b40[13]\b|auth|login|credential/i.test(text) ? 'login or access' :
    /context|too (?:large|long)|token/i.test(text) ? 'conversation too large' : /network|fetch|connect|socket|time.?d? ?out|terminated/i.test(text) ? 'network' :
    /\b5\d\d\b|overload|server/i.test(text) ? 'provider error' : 'unknown reason'}). The worker's session has the details.`;
  // Retries are off, so a failed request, such as one over a usage limit, ends a worker's run. The package
  // would leave it idle and its Lead waiting. A worker that has already reported keeps its own exit file.
  if (child) {
    let reported = false;
    pi.on('tool_result', ({toolName, isError}) => { reported ||= !isError && ['subagent_done', 'caller_ping'].includes(toolName); });
    pi.on('agent_settled', ({aborted}, ctx) => {
      const last: any = ctx.sessionManager.getBranch().findLast(e => e.type === 'message');
      if (!aborted && !reported && last?.message.stopReason === 'error') leave(ctx, failure(String(last.message.errorMessage)));
    });
  }

  // Register only on the first lead assignment. That assignment can happen *after*
  // session_start, so deliver the current startup to the new listeners exactly once.
  async function delegation(ctx: ExtensionContext) {
    if (loaded) return;
    if (panes && !hosted()) throw Error('Lead requires Herdr');
    const { default: register } = await import('@delegate@');
    const pending: any[] = [];
    await register({ ...pi, ...team?.api, on(event: string, handler: any) {
      if (event === 'session_start') pending.push(handler);
      // After a switch away, running workers still report back, but nothing shapes the new role's prompt.
      const prompting = event === 'before_agent_start' || event === 'context';
      return pi.on(event as any, prompting ? (...args: any[]) =>
        active?.role === 'orchestrator' ? handler(...args) : undefined : handler);
    } });
    for (const start of pending) await start(startup, ctx);
    loaded = true;
  }

  // Tools from packages the owner added with pi-pkg, whenever they register. Direct sessions
  // only, never part of a role or its record, so adding or removing a package strands no session.
  // Packages load nothing in workers and may not replace a built-in tool; pi-packages.mjs sees to both.
  const builtins = ['read', 'ls', 'grep', 'find', 'edit', 'write', 'bash'];
  const added = join(getAgentDir(), 'extensions/pi-packages') + '/';
  const usable = (spec: Role) => !direct() ? spec.tools : [...new Set([...spec.tools, ...pi.getAllTools()
    .filter(t => t.sourceInfo.path.startsWith(added) && !builtins.includes(t.name)).map(t => t.name)])];

  function policyRequest(ctx: ExtensionContext, request: object) {
    if (rejectedLaunch) throw Error('Managed sessions require subscription login');
    if (getAgentDir() !== join(homedir(), '.pi/agent')) throw Error('Expected the default Pi home');
    if (!ready) throw Error('Permission extension unavailable');
    if (!policy) throw Error('Permission configuration unavailable');
    const result = JSON.parse(execFileSync('@lookup@', [], {
      cwd: ctx.cwd, input: JSON.stringify({...request, panes, child, expanded, web: !!web, fable: !!bridge}), encoding: 'utf8', timeout: 5000,
    }));
    if (result.error) throw Error(result.error);
    return result;
  }

  function lookup(ctx: ExtensionContext, role: string, text: string, selection: Partial<Selection>, restoring = false): Role {
    if (child && (!role || role !== process.env.PI_SUBAGENT_AGENT ||
        ctx.sessionManager.getSessionFile() !== process.env.PI_HERDR_AGENTS_SESSION)) throw Error('Wrong worker identity');
    const spec: Role = policyRequest(ctx, {role, text, selection, restoring});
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

  function checkWindow(ctx: ExtensionContext, previous: string | undefined, next: Role) {
    if (previous === next.model) return;
    const [provider, id] = next.model.split('/');
    const window = ctx.modelRegistry.find(provider, id)!.contextWindow;
    if (previous) {
      const [fromProvider, fromId] = previous.split('/');
      const prior = ctx.modelRegistry.find(fromProvider, fromId);
      if (prior && prior.contextWindow <= window) return;
    }
    // Pi knows no size right after a compaction. Count its text estimate twice instead of
    // refusing: the session's own model may be gone, so it could never complete a turn.
    const usage = ctx.getContextUsage()?.tokens ?? 2 * ctx.sessionManager.buildSessionProjection().entries
      .flatMap(e => e.messages).reduce((sum, m) => sum + estimateTokens(m), 0);
    if (usage >= window - next.reserve)
      throw Error('Destination context too small. Compact on the current model before switching.');
  }

  async function choose(ctx: ExtensionContext, role: string, text = '', saved?: Selection, provisional = false, migrate = false) {
    applying = true;
    try {
      const spec = lookup(ctx, role, text, {...saved, ...pending}, !!saved);
      if (provisional) {
        const allowed = ['read', 'ls', 'grep', 'find', ...(expanded ? ['write', 'edit', 'bash'] : [])];
        if (!decisions || child || spec.role !== 'general' || spec.children.length ||
            spec.tools.some(t => !allowed.includes(t))) throw Error('Invalid provisional role');
        spec.provisional = true;
        spec.prompt += ' If the task is unclear, ask one short question about the goal, not about roles.';
      }
      // A Lead outside Herdr keeps its session and its own tools, without workers.
      const solo = spec.role === 'orchestrator' && panes && !hosted();
      if (solo) {
        spec.tools = spec.tools.filter(name => name !== 'subagent' && !control.includes(name));
        spec.children = [];
        spec.prompt += ' Delegation is unavailable in this session because it is not in a Herdr terminal. Do the work yourself.';
      }
      if (saved) checkWindow(ctx, saved.model, spec);
      else if (active) checkWindow(ctx, active.model, spec);
      // Pi may already have applied --model; it is not evidence of the previous window.
      else if (migrate && spec.model.startsWith('claude-bridge/') && ctx.sessionManager.getBranch().some(e =>
        e.type === 'message' || e.type === 'custom_message' || e.type === 'compaction' || e.type === 'branch_summary'))
        checkWindow(ctx, undefined, spec);
      await apply(ctx, spec);
      if (!child && context.recovery) spec.tools.push('recall');
      // A worker's launch allowlist is fixed. One started before it listed output_page keeps Pi's own results.
      if (context.capture && spec.tools.includes('bash') &&
          (!child || pi.getAllTools().some(t => t.name === 'output_page'))) spec.tools.push('output_page');
      if (!child && context.todo) spec.tools.push('todo');
      if (!child && context.memory && direct()) spec.tools.push('memory');
      if (spec.role === 'orchestrator' && !solo) await delegation(ctx);
      if (web?.roles.includes(spec.role) && !connected) {
        await (await import('@web@')).default(pi);
        connected = true;
      }
      const names = usable(spec);
      pi.setActiveTools(names);
      const actual = pi.getActiveTools();
      if (actual.some(name => !names.includes(name)) || spec.tools.some(name =>
        !actual.includes(name) && name !== 'bg_wait'))
        throw Error('Unavailable or unexpected tools: ' + actual.join(', '));
      if (!saved || migrate) pi.appendEntry(tag, {role: spec.role, requested: role, policy: policyFor(spec.role), cwd: ctx.cwd, child, provisional});
      recoveryHint = '';
      remember(ctx, spec, migrate || saved?.model !== spec.model || saved?.effort !== spec.effort ||
        (provisional && Object.keys(pending).length > 0));
      routeFailed = false;
      if (!provisional) pending = {};
      if (solo) {
        const note = 'Delegation needs Herdr. This Lead works alone; open the session in a Herdr terminal to use workers.';
        ctx.ui.notify(note, 'warning');
        if (!ctx.hasUI) console.error(note);
      }
    } catch (error) { stop(ctx, String(error)); }
    finally { applying = false; }
  }

  // Every role change in an open session: the operator's /role, and the router's one step from
  // provisional General. The conversation stays; role, tools, model and effort change together.
  // Check everything before touching the current role.
  async function switchRole(ctx: ExtensionContext, role: string, routed = false) {
    const current = active;
    const id = ctx.sessionManager.getSessionId(), leaf = ctx.sessionManager.getLeafId();
    const spec = lookup(ctx, role, '', pending);
    if (current && pinned() && spec.role === current.role) return ctx.ui.notify(`Already ${roleName(current)}`, 'info');
    if (current) checkWindow(ctx, current.model, spec);
    if (!routed && spec.role === 'orchestrator' && panes && !hosted())
      throw Error('Lead requires Herdr');
    cancelRouting();
    const provider = spec.model.split('/')[0];
    if (current && provider !== current.model.split('/')[0]) {
      if (ctx.mode !== 'tui') {
        const note = `Still ${roleName(current)}: ${spec.role} uses ${spec.model}. Confirm the provider change with /role ${spec.role} in the TUI.`;
        ctx.ui.notify(note, 'warning');
        if (!ctx.hasUI) console.error(note);
        return;
      }
      if (!await ctx.ui.confirm(`Switch to ${spec.role} on ${spec.model}?`,
        `The next request sends the active conversation to ${provider}. Prompt caches may not transfer.` +
        (routed ? ` Cancel to stay ${roleName(current)}.` : ''))) return;
    }
    if (active !== current || !idle(ctx) || id !== ctx.sessionManager.getSessionId() || leaf !== ctx.sessionManager.getLeafId())
      throw Error('Session changed; try again');
    // Apply what was checked and confirmed, even if the saved defaults changed meanwhile.
    pending = {model: spec.model, effort: spec.effort};
    await choose(ctx, role);
    if (blocked) ctx.ui.notify(`Switch failed. Run /reload to ${current ? `return to ${current.role}` : 'choose again'}.`, 'warning');
    else if (current) ctx.ui.notify(`Switched from ${roleName(current)} to ${spec.role}`, 'info');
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
    if (rejectedLaunch) return stop(ctx, 'Managed sessions require subscription login');
    try { if (!confirmedRole) pending = launch && !child ? launchSelection() : {}; }
    catch (error) { return stop(ctx, String(error)); }
    const session = ctx.sessionManager;
    const branch = session.getBranch();
    const marker = branch.findLast(e => e.type === 'custom' && e.customType.startsWith('pi-harness:role/'));
    // Another version wrote this record. Never read a role or permission from it.
    const unsupported = marker?.type === 'custom' && marker.customType !== tag;
    if (unsupported && (marker.data as any)?.child === true)
      return stop(ctx, 'Unsupported worker record. Use the matching policy version.');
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
    // A saved model this build no longer offers must not strand the history. Never substitute
    // one silently: the next request would send the conversation to a different model.
    // If no enabled model is usable, the first reason stands.
    const gone = /model not enabled|Missing catalog model|Unsupported effort/;
    function replace(role: string, {model, effort}: Selection) {
      const lost = `Saved model ${model} (${effort}) is unavailable`;
      let small = false;
      // The role's default, else the first enabled model that can hold the conversation.
      for (const candidate of [{}, ...Object.values(choices.catalog).map(model => ({model}))]) {
        try {
          const spec = lookup(ctx, role, '', candidate, true);
          small = true;
          checkWindow(ctx, undefined, spec);
          const file = session.getSessionFile()!.replaceAll("'", `'\\''`);
          return stop(ctx, `${lost}. Exit Pi and run \`pi --session '${file}' --model ${spec.model} --thinking ${spec.effort}\``);
        } catch { /* Try the next one. */ }
      }
      if (small) stop(ctx, `${lost}, and this conversation is too large for every enabled model. Enable a larger one and resume.`);
    }
    // A resumed worker keeps its recorded selection; launch arguments only start a new one.
    if (child && launch && !marker) pending = launchSelection();
    if (marker?.type === 'custom' && !unsupported) {
      const saved = marker.data as any;
      const provisional = saved?.provisional === true && saved.role === 'general' && !child && !!decisions;
      if (typeof saved?.role !== 'string' || !/^[a-z]+(?:-[a-z]+)*$/.test(saved.role) || saved.child !== child || saved.cwd !== ctx.cwd ||
          typeof saved.policy !== 'string' || !/^[a-f0-9]{64}$/.test(saved.policy))
        return stop(ctx, 'Invalid role record, workspace or worker identity. Resume in the original environment.');
      // The launch flag outlives a later /role switch, so only a launch can conflict with the record.
      if (launch && !provisional && requested && requested !== saved.role && requested !== saved.requested)
        return stop(ctx, `This session is ${saved.role}. Resume without --role, then use /role ROLE to switch.`);
      const entry = branch.slice(branch.indexOf(marker) + 1).findLast(e => e.type === 'custom' && e.customType === choiceTag);
      const selection = entry?.type === 'custom' ? entry.data as Selection & {overrides?: Partial<Selection>} : undefined;
      const missing = !selection?.model || !selection.effort || typeof selection.model !== 'string';
      const migrate = saved.policy !== policyFor(saved.role) || missing;
      // Only the rules changed: the owner's own session continues in its role under the current
      // rules, checked again below. A worker keeps the rules it was started with.
      const updated = migrate && !missing && canRecover && !recoverAs;
      if (migrate && !updated && (!canRecover || recoverAs !== saved.role))
        return offer(missing ? 'Missing managed selection; recovery uses role defaults.' : 'Permissions changed.', saved.role);
      // A bad launch flag is its own error, unless the saved choice is unavailable as well.
      const lost = ({model, effort}: Selection) => {
        try { lookup(ctx, saved.role, '', {model, effort}, true); return false; }
        catch (error) { return gone.test(String(error)); }
      };
      if (provisional) pending = {...selection?.overrides, ...pending};
      // Explicit recovery reassigns the saved role, not its pending classification state.
      const unclassified = provisional && (!migrate || updated);
      await choose(ctx, saved.role, '', missing ? undefined : {model: selection.model, effort: selection.effort}, unclassified, migrate);
      if (canRecover && !missing && gone.test(blocked) && lost(selection)) replace(saved.role, selection);
      if (updated && !blocked) {
        const note = `Permission rules changed since this session was last used. It continues as ${roleName(active!)} under the current rules.`;
        ctx.ui.notify(note, 'info');
        if (!ctx.hasUI) console.error(note);
      }
      if (unclassified && requested && !blocked) await choose(ctx, String(requested));
    } else if (unsupported || branch.some(e => e.type === 'message')) {
      // Never infer authority from prose, or borrow the role of a sibling branch.
      const otherRole = !unsupported && session.getEntries().some(e => e.type === 'custom' && e.customType.startsWith('pi-harness:role/'));
      if (otherRole) return stop(ctx, 'No role on this branch. Return to a managed branch with /tree.');
      const reason = unsupported ? 'Unsupported role record.' : 'No managed role.';
      if (!canRecover || !recoverAs) return expanded
        ? offer(reason + ' General can write. Choose a trusted role.', 'reviewer')
        : offer(reason + ' Choose a trusted role; general is read-only.', 'general');
      await choose(ctx, recoverAs, '', undefined, false, true);
    } else if (child) await choose(ctx, process.env.PI_SUBAGENT_AGENT || '');
    else if (requested) await choose(ctx, String(requested));
    else ctx.ui.setStatus(tag, decisions ? `Role: auto (${engine})` : 'Role: auto');
  }

  pi.on('session_start', async (event, ctx) => {
    startup = event;
    starting = event.reason === 'startup';
    await restore(ctx, event.reason === 'startup');
    // /reload ends a running check and saves its report, which is then still unread.
    if (event.reason === 'reload' && active?.role === 'orchestrator') team?.wakeWhenIdle();
  });
  pi.on('session_tree', async (_, ctx) => { await restore(ctx); });
  // Compaction can send history without passing through the prompt gate.
  pi.on('session_before_compact', (_, ctx) => {
    if (blocked || (active && ref(ctx.model) !== active.model)) return {cancel: true};
  });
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
  function idle(ctx: ExtensionContext) {
    return !applying && !routing && ctx.isIdle() && !ctx.hasPendingMessages();
  }

  async function changeDefault(ctx: ExtensionContext, words: string[]) {
    const list = !words.length || words.join(' ') === 'list';
    const reset = words[0] === 'reset';
    if (!list && words.length !== (reset ? 2 : 3))
      throw Error('Use /role model ROLE MODEL EFFORT, /role model reset ROLE or /role model list');
    const change = list ? undefined : reset ? {role: words[1], reset} : {role: words[0], model: words[1], effort: words[2]};
    const {roles, target, revision, preset, overrides, repair, remaining} = policyRequest(ctx, {operation: 'defaults', change});
    if (blocked && !repair) throw Error(blocked);
    if (list) return ctx.ui.notify([`Role defaults (${preset}; * override)`, ...Object.keys(roles).map(name =>
      `${name}${overrides[name] ? '*' : ''}: ${roles[name].model} ${roles[name].effort}`),
      `Change: /role model ROLE MODEL EFFORT · ${models.join(', ')} · ${efforts.join(', ')}`,
      'Undo: /role model reset ROLE', ...editTotals(choices.catalog)].join('\n'), 'info');
    const current = active, priorBlock = blocked;
    const id = ctx.sessionManager.getSessionId(), leaf = ctx.sessionManager.getLeafId();
    const unchanged = () => active === current && blocked === priorBlock && idle(ctx) &&
      id === ctx.sessionManager.getSessionId() && leaf === ctx.sessionManager.getLeafId();
    if (repair) {
      // Repair only the defaults file. Never clear a session or launch block,
      // change the model behind the prompt gate, or replay a previous request.
      if (!reset || !await ctx.ui.confirm(`Remove incompatible ${target} override?`,
        'Only this saved default will be removed. No session will be resumed or switched.')) return;
      if (!unchanged()) throw Error('Session changed; try again');
      policyRequest(ctx, {operation: 'save', expected: revision, change});
      ctx.ui.notify(`Removed ${target} override. ` + (remaining.length ?
        `Run /role model reset ${remaining[0]}` : 'Run /reload between turns to recheck the session.'), 'info');
      return;
    }
    const selection: Selection = roles[target];
    const match = current?.role === target;
    const validate = () => {
      const spec = lookup(ctx, target === 'user' ? 'general' : target, '', selection);
      if (match) checkWindow(ctx, current!.model, spec);
    };
    validate();
    if (!await ctx.ui.confirm(`${reset ? 'Reset' : 'Save'} ${target} → ${selection.model} · ${selection.effort}?`,
      'Applies to new sessions and workers. ' + (match ? 'Switch now: the next request sends active history to this provider.' :
        'Other active roles keep their selections.') + (reviewClaude ? ' Luna reviews Claude actions using selected history.' : ''))) return;
    if (!unchanged()) throw Error('Session changed; try again');
    validate();
    applying = true;
    try {
      try {
        if (match) await apply(ctx, selection);
        policyRequest(ctx, {operation: 'save', expected: revision, change});
      } catch (error) {
        if (match) await apply(ctx, current!);
        throw error;
      }
      if (match) {
        pending = {};
        remember(ctx, {...current!, ...selection}, true);
      }
      ctx.ui.notify(`Saved ${target}: ${selection.model} · ${selection.effort}`, 'info');
    } catch (error) {
      if (current && (ref(ctx.model) !== current.model || pi.getThinkingLevel() !== current.effort)) stop(ctx, 'Selection rollback failed');
      throw error;
    } finally { applying = false; }
  }

  let benchmarking = false;
  async function benchmark(ctx: ExtensionContext, words: string[]) {
    if (!bench) throw Error('Enable programs.pi-harness.bench.enable to include /role benchmark');
    if (benchmarking && words[0] !== 'results') throw Error('Benchmark already in progress');
    if (words.length > 1 || (words.length && !['plan','results','again'].includes(words[0])))
      throw Error('Use /role benchmark [plan|results|again]');
    const id = ctx.sessionManager.getSessionId(), leaf = ctx.sessionManager.getLeafId();
    const run = async (...args: string[]) => {
      const result = await promisify(execFile)(bench, ['role-suite', ...args], {cwd: ctx.cwd, encoding: 'utf8'})
        .catch(() => { throw Error('Benchmark stopped. Check /role benchmark results and pi-bench report before continuing.'); });
      return JSON.parse(result.stdout);
    };
    if (words[0] === 'results') return ctx.ui.notify((await run('--results')).summary, 'info');
    benchmarking = true;
    try {
      const args = words[0] === 'again' ? ['--again'] : [];
      const snapshot = policyRequest(ctx, {operation: 'defaults'});
      const plan = await run(...args);
      if (plan.revision !== snapshot.revision) throw Error('Benchmark role configuration mismatch');
      if (words[0] === 'plan' || !plan.requests && !plan.submitted) return ctx.ui.notify(plan.summary, 'info');
      if (!await ctx.ui.confirm('Run the role benchmark?', plan.summary + '\nConfirm included quota and paid overage disabled. No automatic retries.')) return;
      if (blocked || !idle(ctx) || id !== ctx.sessionManager.getSessionId() || leaf !== ctx.sessionManager.getLeafId()) return;
      ctx.ui.notify('Running role benchmark. /role benchmark results shows the saved report.', 'info');
      ctx.ui.notify((await run(...args, '--execute', plan.digest, '--confirm-no-overage')).summary, 'info');
    } finally { benchmarking = false; }
  }

  const direct = () => !child && !process.env.PI_HERDR_AGENTS_SESSION && !process.env.PI_SUBAGENT_AGENT;
  const pinned = () => !!active && !active.provisional;
  const choosable = () => !blocked && direct();
  const pinnable = choices.roles.filter(name => name !== 'user'); // Browser evaluation only.
  function help() {
    return [
      choosable() && `/role ROLE: ${pinned() ? 'switch to' : 'choose'} ${pinnable.join(', ')}`,
      '/role model: see or change the model and effort each role uses',
      bench && '/role benchmark: test the current role models',
    ].filter(Boolean).join('\n');
  }
  // Each value replaces everything typed after "/role ".
  function complete(prefix: string) {
    const words = prefix.split(/\s+/), typed = words.pop()!;
    const [verb, ...rest] = words;
    let next: [string, string?][] = [];
    if (!verb) {
      const recover = /\/role (recover \S+)/.exec(recoveryHint)?.[1];
      if (recover) next.push([recover, 'resume this paused session']);
      next.push(['model', 'see or change the model each role uses']);
      if (bench) next.push(['benchmark', 'test the current role models']);
      if (choosable()) next.push(...pinnable.map((name): [string, string] => [name, pinned() ? 'switch this session to this role' : 'use this role for the session']));
    } else if (verb === 'model') {
      if (!rest.length) next = [['list', 'show every role'], ['reset', 'restore a default'],
        ...choices.roles.map((name): [string] => [name])];
      else if (rest.length === 1) next = (rest[0] === 'reset' ? choices.roles : rest[0] === 'list' ? [] : models).map(name => [name]);
      else if (rest.length === 2 && rest[0] !== 'reset') next = efforts.map(name => [name]);
    } else if (verb === 'benchmark' && bench && !rest.length)
      next = [['plan', 'show the plan without running'], ['results', 'show the saved report'], ['again', 'start a new run']];
    const head = words.length ? words.join(' ') + ' ' : '';
    const items = next.filter(([word]) => word.startsWith(typed))
      .map(([word, description]) => ({value: head + word, label: word, description}));
    // A complete command must submit on Enter, not reopen the list.
    return !items.length || items.some(item => item.value === prefix) ? null : items;
  }

  pi.registerCommand('role', {
    description: 'Show or choose a role, or change the model each role uses',
    getArgumentCompletions: complete,
    async handler(args, ctx) {
      const [operation, ...words] = args.trim().split(/\s+/);
      if (operation === 'model' || operation === 'benchmark') {
        const reset = operation === 'model' && words[0] === 'reset' && words.length === 2;
        if ((blocked && !reset) || child || process.env.PI_HERDR_AGENTS_SESSION || process.env.PI_SUBAGENT_AGENT ||
            ctx.mode !== 'tui' || !idle(ctx)) return ctx.ui.notify(blocked || 'Requires an idle direct TUI session', 'warning');
        try {
          if (operation === 'model') await changeDefault(ctx, words);
          else await benchmark(ctx, words);
        } catch (error) { ctx.ui.notify(String(error), 'error'); }
        return;
      }
      const recovery = /^recover\s+([a-z]+(?:-[a-z]+)*)$/.exec(args.trim());
      if (recovery && recoveryHint && ctx.mode === 'tui') {
        if (applying || routing || !ctx.isIdle() || ctx.hasPendingMessages()) return ctx.ui.notify('Recover between turns', 'warning');
        const id = ctx.sessionManager.getSessionId(), leaf = ctx.sessionManager.getLeafId();
        const role = recovery[1];
        if (!await ctx.ui.confirm(`Resume as ${role} under current policy?`,
          'Only recover trusted history. Missing selections use role defaults. ' +
          (expanded ? 'Expanded roles: General can edit files. All roles can request shell commands. ' : 'Writers can edit files. ') +
          'The next prompt sends history to the selected model.')) return;
        if (id !== ctx.sessionManager.getSessionId() || leaf !== ctx.sessionManager.getLeafId() || !recoveryHint ||
            applying || routing || !ctx.isIdle() || ctx.hasPendingMessages()) return;
        await restore(ctx, false, role);
        if (active) ctx.ui.notify(`Recovered ${roleName(active)}. Review /model before sending a prompt.`, 'info');
        return;
      }
      if (args.trim().startsWith('recover')) return ctx.ui.notify(recoveryHint || blocked || 'No recovery needed', 'info');
      if (!choosable() || /^(?:help)?$/.test(args.trim())) {
        const status = blocked || (routeFailed ? 'Choose /role ROLE' : active ? roleName(active) : 'auto');
        const receipt = ctx.sessionManager.getBranch().findLast(e => e.type === 'usage' && e.kind === 'role');
        const note = receipt?.type === 'usage' && receipt.note;
        return ctx.ui.notify((note ? `${status} · classifier: ${note}` : status) + '\n' + help(), 'info');
      }
      if (applying || !ctx.isIdle() || ctx.hasPendingMessages()) return ctx.ui.notify('Choose between turns', 'warning');
      if (pinned() && ctx.mode !== 'tui') return ctx.ui.notify('Switching roles requires a direct TUI session', 'warning');
      try { await switchRole(ctx, args.trim()); }
      catch (error) {
        ctx.ui.notify(`Role unchanged: ${error}`, 'error');
        if (!ctx.hasUI) console.error(`Role unchanged: ${error}`);
      }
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
          try { lookup(ctx, 'general', '', pending); } // Reject unsafe settings before any disclosure.
          catch (error) {
            if (error instanceof Error && error.message.startsWith('Incompatible override.')) {
              stop(ctx, error.message);
              return {action: 'handled'};
            }
            throw error;
          }
          const signal = ctx.signal ? AbortSignal.any([ctx.signal, controller.signal]) : controller.signal;
          role = await classify(ctx, event, signal);
          if (signal.aborted) return {action: 'handled'};
        }
      } catch { /* No provider diagnostics in a session. */ }
      finally { if (routing === controller) routing = undefined; }
      if (controller.signal.aborted || blocked) return {action: 'handled'};
      const refuse = (message: string) => {
        ctx.ui.notify(message, 'warning');
        if (!ctx.hasUI) console.error(message);
        return {action: 'handled' as const};
      };
      if (!role) {
        // Provisional General already has a role: refuse this prompt, classify the next one.
        if (active) return refuse('Auto role blocked this prompt: unsupported input or classifier failure. Send it again to retry, or use /role ROLE.');
        routeFailed = true;
        ctx.ui.setStatus(tag, 'Role: choose manually');
        return refuse('Auto role blocked: unsupported input or classifier failure. Use /role ROLE and resend, or restart with --role ROLE.');
      }
      if (!active) await choose(ctx, role, '', undefined, role === 'general');
      else if (role !== 'general') {
        try { await switchRole(ctx, role, true); }
        catch (error) { return refuse(`Auto role blocked this prompt: ${error}. Send it again to retry, or use /role ROLE.`); }
      }
    } else if (!active && !blocked) await choose(ctx, '', event.text);
    if (!active) {
      if (blocked && ctx.hasUI) ctx.ui.notify(blocked, 'warning');
      return {action: 'handled'};
    }
    if (ref(ctx.model) !== active.model || pi.getThinkingLevel() !== active.effort) {
      stop(ctx, 'Unconfirmed model or effort change. Resume the session.');
      return {action: 'handled'};
    }
    pi.setActiveTools(usable(active));
    return {action: 'continue'};
  });
  pi.on('before_agent_start', ({ systemPromptOptions }, ctx) => {
    starting = false;
    const note = notes[models.find(name => choices.catalog[name] === ref(ctx.model)) ?? ''];
    if (active) systemPromptOptions.sections.managed_role = active.prompt + (note ? '\n' + note : '');
  });
  edits(pi);
  pi.on('tool_call', async (event, ctx) => {
    if (!active || !usable(active).includes(event.toolName)) return {block: true, reason: 'Outside managed role'};
    if (event.toolName === 'subagent') {
      const input = event.input as any;
      const keys = !panes ? ['agent', 'task', 'async'] : ['agent', 'name', 'task', ...checks ? ['accept'] : [], ...input.resume === undefined ? ['model', 'thinking'] : ['resume']];
      if (!active.children.includes(input.agent) || !input.task || (panes && !input.name) ||
          Object.keys(input).some(key => !keys.includes(key)))
        return {block: true, reason: 'Use a named worker and only these fields: ' + keys.join(', ')};
      // Resolve both here, so the reviewer, the launcher and the worker all see the same choice.
      // Portable workers take theirs from a static card, which these defaults always match.
      try {
        const resumed = team && input.resume !== undefined ? team.resumable(ctx, input) : undefined;
        const fallback: Selection = resumed ? {model: resumed.model, effort: resumed.thinking as Selection['effort']} :
          policyRequest(ctx, {operation: 'defaults'}).roles[input.agent];
        const model = choices.catalog[input.model] ?? input.model ?? fallback.model;
        const effort = input.thinking ?? fallback.effort;
        if (!Object.values(choices.catalog).includes(model) || !efforts.includes(effort))
          throw Error(`choose a model from ${models.join(', ')} and thinking from ${efforts.join(', ')}`);
        lookup(ctx, 'general', '', {model, effort}); // Login, supported effort and provider pauses.
        if (panes) Object.assign(input, {model, thinking: effort});
        if (input.accept && !await routine?.(input.accept.run, ctx)) throw Error('accept.run needs review, and nobody reviews it when it ' +
          'runs. Give a plain test command inside this directory that bash runs without approval, or leave accept out and check yourself');
      } catch (error) { return {block: true, reason: `Worker not started: ${error}`}; }
    }
  });
  if (auto && (!child || expanded)) {
    let refused = '';
    // Without a model, the reviewer is not one of Pi's chat models. The role itself is still checked.
    const checkReviewer = (ctx: ExtensionContext, model?: string) => {
      if (!active || blocked || ref(ctx.model) !== active.model) throw Error('Inactive role');
      // A worker must keep its own identity and fixed model during preflight.
      let checked: Role;
      try {
        checked = child || !model ? lookup(ctx, active.role, '', {model: active.model, effort: active.effort}, true) :
          lookup(ctx, 'general', '', {model, effort: 'low'});
        refused = '';
      } catch (error) {
        // The review engine refuses without a reason. Tell the operator once what to do.
        if (refused !== String(error)) {
          refused = String(error);
          ctx.ui.notify('Automatic review stopped. ' + refused, 'warning');
          if (!ctx.hasUI) console.error('Automatic review stopped. ' + refused);
        }
        throw error;
      }
      if (model && !checked.models.includes(model)) throw Error('Unauthorized reviewer');
      return {role: active.role, worker: child, inspection: !active.tools.includes('write')};
    };
    // Keep the input and tool guards registered even if the optional adapter
    // fails during startup. Never continue with a partially registered gate.
    try { routine = (await import(auto)).default(pi, permissions, checkReviewer, reviewClaude); }
    catch {
      pi.on('session_start', (_, ctx) => stop(ctx, 'Auto review unavailable. Repair the installation or disable native.autoMode.'));
      return;
    }
  } else permissions(pi);
  if (bridge) (await import(bridge)).default(pi);
  if (!child) {
    if (decisions) {
      try {
        // Provider choice affects unresolved sessions, never an assigned role.
        engine = readFileSync(new URL('./router', import.meta.url), 'utf8').trim();
        classify = (await import(decisions)).default(pi, engine);
      } catch { engine = 'unavailable'; } // Explicit roles still work.
    }
    if (context.recovery) (await import(context.recovery)).default(pi);
    if (context.memory && direct()) (await import(context.memory)).default(pi);
  }
  if (sandbox) {
    // Replaces the built-in bash, here and in workers. Without it, no role starts.
    try { (await import(sandbox)).default(pi); }
    catch {
      pi.on('session_start', (_, ctx) => stop(ctx, 'Sandbox unavailable. Repair the installation or disable native.sandbox.'));
      return;
    }
  }
  if (context.capture) (await import(context.capture)).default(pi);
  if (!child && context.todo) await (await import(context.todo)).default(pi);
  ready = true;
}
