// The Lead's own Herdr workers: list them, resume one, and keep their reports when the owner
// interrupts. The package starts, stops and supervises them; this adds only what it lacks.
import { lstatSync, readdirSync, readFileSync } from 'node:fs';
import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';

type Worker = {ids: string[]; name: string; agent: string; model: string; thinking: string; file: string; reported: boolean};
type Request = {resume?: unknown; agent?: unknown; name: string; task: string; model?: string; thinking?: string};
// The package's own process-wide table. It outlives /reload.
const runtime = () => (globalThis as any)[Symbol.for('pi-subagents/runtime')];
const rows = (): any[] => [...runtime()?.runningSubagents?.values() ?? []];

// Only results the host wrote into this conversation make a worker the Lead's own.
function records(ctx: ExtensionContext) {
  const found = new Map<string, Worker>();
  for (const e of ctx.sessionManager.getEntries()) {
    if (e.type === 'custom_message' && ['subagent_result', 'subagent_ping'].includes(e.customType)) {
      const worker = found.get((e.details as any)?.sessionFile);
      if (worker) worker.reported = true;
    }
    if (e.type !== 'message' || e.message.role !== 'toolResult' || e.message.toolName !== 'subagent' || e.message.isError) continue;
    const {id, name, agent, model, thinking, sessionFile: file} = e.message.details as any ?? {};
    if (![id, name, agent, model, thinking, file].every(value => value && typeof value === 'string')) continue;
    found.set(file, {ids: [...found.get(file)?.ids ?? [], id], name, agent, model, thinking, file, reported: false});
  }
  return [...found.values()];
}

function state(row: any) {
  const {session} = runtime();
  const seen = session.observe(session.getControlTaskId(row.id));
  if (row.cancelState) return 'ending';
  if (row.lifecycle.turn.kind === 'interrupted') return 'paused';
  return seen?.activity?.phase === 'waiting' ? 'idle' : 'running';
}

// A worker can outlive a Lead that crashed. Pi names itself, and the launcher names its session.
function orphaned(file: string) {
  if (process.platform !== 'linux') return false;
  return readdirSync('/proc').some(pid => {
    try {
      return /^\d+$/.test(pid) && readFileSync(`/proc/${pid}/comm`, 'utf8').trim() === 'pi' &&
        readFileSync(`/proc/${pid}/environ`, 'utf8').split('\0').includes('PI_HERDR_AGENTS_SESSION=' + file);
    } catch { return false; } // Gone, or another user's.
  });
}

export default function workers(pi: ExtensionAPI, policyFor: (role: string) => string) {
  const opening = new Set<string>();

  // Two processes on one session would corrupt it, and the worker itself refuses a changed
  // role, workspace or policy only after it has a terminal. Check all of that first.
  function resumable(ctx: ExtensionContext, {resume, agent}: Request): Worker {
    const worker = records(ctx).find(w => w.file === resume || w.ids.includes(resume as string));
    if (!worker) throw Error('that is not a worker of this conversation. subagents_list shows them');
    if (worker.agent !== agent) throw Error(`that worker is ${worker.agent}. A resumed worker keeps its role`);
    if (opening.has(worker.file) || rows().some(row => row.sessionFile === worker.file) || orphaned(worker.file))
      throw Error('its process is still there. End it with subagent_cancel, then resume it');
    let saved: any[], launched: any, links: number;
    try {
      const file = lstatSync(worker.file);
      if (!file.isFile()) throw Error();
      links = file.nlink;
      // A killed worker may leave a partial last line.
      saved = readFileSync(worker.file, 'utf8').split('\n').flatMap(line => { try { return [JSON.parse(line)]; } catch { return []; } });
      launched = JSON.parse(readFileSync(worker.file + '.pi-herdr-subagent-policy.json', 'utf8'));
    } catch { throw Error('it saved no session to resume. Launch a new worker'); }
    if (links > 1) throw Error('its session file has more than one name (hard link). Launch a new worker');
    const roles = saved.filter(e => e.type === 'custom' && String(e.customType).startsWith('pi-harness:role/'));
    if (!roles.length || launched.agent !== worker.agent || saved.find(e => e.type === 'session')?.cwd !== ctx.cwd ||
        roles.some(({customType, data}) => customType !== 'pi-harness:role/v1' || data?.role !== worker.agent ||
          data.child !== true || data.cwd !== ctx.cwd))
      throw Error('its saved role or directory does not match its launch. Launch a new worker');
    if (roles.at(-1).data.policy !== policyFor(worker.agent))
      throw Error('the permission rules changed since it started. Launch a new worker');
    // It starts on its last saved selection, which can differ from its launch.
    const {model, effort} = saved.findLast(e => e.type === 'custom' && e.customType === 'pi-harness:selection/v1')?.data ?? {};
    if (!model || !effort) throw Error('it saved no model and effort. Launch a new worker');
    return {...worker, model, thinking: effort};
  }

  function list(ctx: ExtensionContext) {
    const live = rows(), own = records(ctx);
    const line = (id: string, {name, agent, model = '', thinking = '', file}: Omit<Worker, 'ids' | 'reported'>, status: string) =>
      `${id} · ${JSON.stringify(name)} · ${[agent, model, thinking].filter(Boolean).join(' ')} · ${status} · ${file}`;
    return [
      ...live.map(row => line(row.id, own.find(w => w.file === row.sessionFile) ?? {...row, file: row.sessionFile}, state(row))),
      ...own.filter(w => !live.some(row => row.sessionFile === w.file)).slice(-20).reverse()
        .map(w => line(w.ids.at(-1)!, w, w.reported ? 'ended' : 'ended without a report')),
    ];
  }

  // The package forgets a worker once it hands over the report. As a steering message that report can
  // be lost (Escape, Alt+Up) or stay queued (/compact). Sent without a turn, Pi adds it at once, or when
  // the current turn ends, in order and whatever stops the turn. One turn then reads all that are new.
  type Report = Parameters<ExtensionAPI['sendMessage']>[0];
  let context: ExtensionContext, running = false, stopped = false, waking = false;
  const unread = (ctx: ExtensionContext, pending: any[] = []) => {
    const all: any[] = [...ctx.sessionManager.getBranch(), ...pending];
    return all.slice(all.findLastIndex(e => e.message?.role === 'assistant') + 1).some(e => e.customType?.startsWith('subagent_'));
  };
  function wake() {
    if (running || stopped || waking) return;
    waking = true;
    pi.sendMessage({customType: 'pi-harness:reports', content: 'Continue with the worker messages above.', display: false}, {triggerTurn: true});
  }
  // Saving a report does not make Pi idle: a manual compaction may still be running or finishing.
  function wakeWhenIdle() {
    try {
      if (running || stopped) return;
      if (!context.isIdle()) setTimeout(wakeWhenIdle, 250).unref();
      else if (unread(context)) wake();
    } catch { /* This conversation was replaced. */ }
  }
  pi.on('session_start', (_, ctx) => {
    context = ctx;
    // An interrupted turn stays interrupted after /reload.
    const last: any = ctx.sessionManager.getBranch().findLast(e => e.type === 'message');
    stopped = last?.message.role === 'toolResult' || last?.message.stopReason === 'aborted';
  });
  pi.on('agent_start', () => { running = true; stopped = waking = false; });
  pi.on('agent_before_settle', ({context: {pendingMessages}}, ctx) => !stopped && unread(ctx, pendingMessages) ? {continue: true} : undefined);
  pi.on('agent_settled', ({aborted}, ctx) => {
    running = false;
    if (aborted) stopped = true; // Until the owner's next prompt.
    else if (unread(ctx)) wake();
  });
  pi.on('session_compact_failed', ({aborted}) => { if (aborted) stopped = true; }); // Escape, also in an automatic one.

  let reopen: any;
  return {
    resumable,
    // What the package gets instead of Pi's own functions.
    api: {
      sendMessage(report: Report, options: Parameters<ExtensionAPI['sendMessage']>[1]) {
        if (!options?.triggerTurn) return pi.sendMessage(report, options);
        pi.sendMessage(report, {triggerTurn: false});
        if (context.isIdle()) wake();
        else wakeWhenIdle();
      },
      registerTool(tool: any) {
        if (tool.name === 'subagent_resume') reopen = tool;
        if (tool.name === 'subagents_list') return pi.registerTool({
          ...tool, label: 'List Workers', renderResult: undefined, promptSnippet: 'List your workers and their state',
          description: 'List your workers: ID, name, role and model, state (running, paused, idle, ending, ended) and session file.',
          async execute(_id: string, _params: unknown, _signal: unknown, _update: unknown, ctx: ExtensionContext) {
            return {content: [{type: 'text', text: list(ctx).join('\n') || 'No workers yet.'}], details: {}};
          },
        });
        if (tool.name !== 'subagent') return pi.registerTool(tool);
        const {parameters} = tool;
        // One tool for both, so resuming passes the same approval as launching.
        pi.registerTool({
          ...tool,
          parameters: {...parameters, properties: {...parameters.properties, resume: {type: 'string', description:
            'ID or session file of your own ended worker. Reopens its session with this task, in its original role and last model. ' +
            'Give the same agent, and no model or thinking.'}}},
          async execute(id: string, params: Request, signal: unknown, update: unknown, ctx: ExtensionContext) {
            if (params.resume === undefined) return tool.execute(id, params, signal, update, ctx);
            const {file, agent, model, thinking} = resumable(ctx, params); // Again: approval takes time.
            if (model !== params.model || thinking !== params.thinking) throw Error('its model or effort changed after the review. Try again');
            opening.add(file);
            try {
              const result = await reopen.execute(id, {sessionPath: file, name: params.name, autoExit: false, message: params.task +
                '\n\nWhen finished, write the complete report as your final message and call subagent_done.'}, signal, update, ctx);
              return result.details?.error ? result : {...result, details: {...result.details, agent, model, thinking, sessionFile: file}};
            } finally { opening.delete(file); }
          },
        });
      },
    },
  };
}
