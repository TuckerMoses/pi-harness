// The Lead's own Herdr workers: list them, resume one, and keep their reports when the owner
// interrupts, with a test run of the host's own. The package starts, stops and supervises them; this
// adds only what it lacks.
import { lstatSync, readdirSync, readFileSync, rmSync } from 'node:fs';
import { homedir } from 'node:os';
import { join, relative, resolve } from 'node:path';
import type { ExtensionAPI, ExtensionContext } from '@earendil-works/pi-coding-agent';

type Worker = {ids: string[]; name: string; agent: string; model: string; thinking: string; file: string; reported: boolean};
type Accept = {run: string; timeoutSec?: number};
type Request = {resume?: unknown; agent?: unknown; name: string; task: string; model?: string; thinking?: string; accept?: Accept};
// The package's own process-wide table. It outlives /reload.
const runtime = () => (globalThis as any)[Symbol.for('pi-subagents/runtime')];
const rows = (): any[] => [...runtime()?.runningSubagents?.values() ?? []];

// A killed worker may leave a partial last line.
const lines = (file: string): any[] => readFileSync(file, 'utf8').split('\n')
  .flatMap(line => { try { return [JSON.parse(line)]; } catch { return []; } });

// test_x.py, x_test.go, x.spec.ts, conftest.py, FooTests.cs, TestFoo.java, and tests/, __tests__/, FooTests/.
const testFile = new RegExp([/(?:^|\/)(?:tests?|spec|__tests__|__snapshots__|testdata|e2e|[\w.-]+(?:Tests?|[._-]tests?))\//,
  /(?:^|[/._-])(?:tests?|specs?|conftest)[._-](?![^/]*md$)[^/]*$/, /[a-z\d](?:Tests?|Spec)\.\w+$/, /(?:^|\/)Test[A-Z][^/]*$/].map(r => r.source).join('|'));

// Plain ASCII, so a file name cannot start a line that looks like the host's.
const quoted = (path: string) => JSON.stringify(path).replace(/[^ -~]/g, c => '\\u' + c.charCodeAt(0).toString(16).padStart(4, '0'));

// From the worker's own finished edit and write calls, never from its report. Shell commands are not seen.
function changedTests(file: string) {
  try {
    const saved = lines(file), cwd = saved.find(e => e.type === 'session').cwd;
    if (saved.findLast(e => e.customType === 'pi-harness:role/v1')?.data.role === 'tester') return '';
    const done = new Set(saved.flatMap(({message: m}) => m?.role === 'toolResult' && !m.isError ? [m.toolCallId] : []));
    const paths = saved.flatMap(({message: m}) => m?.role === 'assistant' ? m.content : [])
      .filter(c => c.type === 'toolCall' && ['edit', 'write'].includes(c.name) && done.has(c.id))
      .map(c => relative(cwd, resolve(cwd, String(c.arguments.path).replace(/^@/, '').replace(/^~(?=\/|$)/, homedir()))));
    const found = [...new Set(paths)].filter(path => testFile.test(path));
    return found.length ? '\nThis worker changed test files. Read their diff: ' + found.slice(0, 20).map(quoted).join(', ') +
      (found.length > 20 ? ` and ${found.length - 20} more` : '') : '';
  } catch { return '\nChanged test files: unknown, its session could not be read.'; }
}

// What to run once each worker ends, by session file. Like the workers, it outlives /reload.
const wanted: Map<string, Accept & {cwd: string}> = (globalThis as any)[Symbol.for('pi-harness:accept')] ??= new Map();

// Conversations whose compaction the owner stopped. Nothing in the saved session shows that.
const halted: Set<string> = (globalThis as any)[Symbol.for('pi-harness:halted')] ??= new Set();

// The package's own runner: a process group with a time limit, which is also killed when Pi exits.
async function verdict(library: string, {run, timeoutSec = 600, cwd}: Accept & {cwd: string}, signal: AbortSignal) {
  try {
    const [{runAcceptCommand}, {verdictFromCommand, describeAcceptVerdict}, {encodeHostValue}] = await Promise.all(
      ['adapters/pi/accept-runner.js', 'core/accept.js', 'core/host-text.js'].map(name => import(join(library, name))));
    // Bash, as for the bash tool. With pipefail, failing tests piped into tail still fail.
    const result = await runAcceptCommand({run: `exec bash -o pipefail -c '${run.replaceAll("'", `'\\''`)}'`,
      cwd, timeoutMs: timeoutSec * 1000, signal});
    const started = ![126, 127].includes(result.exitCode);
    const outcome = verdictFromCommand(started ? result : {...result, kind: 'spawn-error', error: `exit ${result.exitCode}`}, {run, timeoutSec});
    return 'Check: ' + describeAcceptVerdict(outcome) + (outcome.output ?
      `\nCheck output (its end, encoded): ${encodeHostValue(outcome.output.slice(-1500), 3000)}` : '');
  } catch (error) { return `Check: error (${JSON.stringify(String(error))})`; }
}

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

export default function workers(pi: ExtensionAPI, policyFor: (role: string) => string, library: string,
    mayRun: (command: string, ctx: ExtensionContext) => Promise<boolean>) {
  const opening = new Set<string>();
  const checking = new Map<string, () => void>(); // Ends the check and saves its report.

  // Two processes on one session would corrupt it, and the worker itself refuses a changed
  // role, workspace or policy only after it has a terminal. Check all of that first.
  function resumable(ctx: ExtensionContext, {resume, agent}: Request): Worker {
    const worker = records(ctx).find(w => w.file === resume || w.ids.includes(resume as string));
    if (!worker) throw Error('that is not a worker of this conversation. subagents_list shows them');
    if (worker.agent !== agent) throw Error(`that worker is ${worker.agent}. A resumed worker keeps its role`);
    if (checking.has(worker.file)) throw Error('its accept check is still running. Wait for the report');
    if (opening.has(worker.file) || rows().some(row => row.sessionFile === worker.file) || orphaned(worker.file))
      throw Error('its process is still there. End it with subagent_cancel, then resume it');
    let saved: any[], launched: any, links: number;
    try {
      const file = lstatSync(worker.file);
      if (!file.isFile()) throw Error();
      links = file.nlink;
      saved = lines(worker.file);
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
        .map(w => line(w.ids.at(-1)!, w, checking.has(w.file) ? 'checking' : w.reported ? 'ended' : 'ended without a report')),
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
    stopped = last?.message.role === 'toolResult' || last?.message.stopReason === 'aborted' || halted.has(ctx.sessionManager.getSessionId());
  });
  pi.on('agent_start', (_, ctx) => { running = true; stopped = waking = false; halted.delete(ctx.sessionManager.getSessionId()); });
  pi.on('agent_before_settle', ({context: {pendingMessages}}, ctx) => !stopped && unread(ctx, pendingMessages) ? {continue: true} : undefined);
  pi.on('agent_settled', ({aborted}, ctx) => {
    running = false;
    if (aborted) stopped = true; // Until the owner's next prompt.
    else if (unread(ctx)) wake();
  });
  pi.on('session_shutdown', () => { for (const end of checking.values()) end(); checking.clear(); });
  pi.on('session_compact_failed', ({aborted}, ctx) => { // Escape, also in an automatic one.
    if (aborted) { stopped = true; halted.add(ctx.sessionManager.getSessionId()); }
  });

  let reopen: any;
  return {
    resumable, wakeWhenIdle,
    // What the package gets instead of Pi's own functions.
    api: {
      sendMessage(report: Report, options: Parameters<ExtensionAPI['sendMessage']>[1]) {
        if (!options?.triggerTurn) return pi.sendMessage(report, options);
        const {sessionFile: file, resultContent, exitCode, errorMessage, cancellation} = report.details as any ?? {};
        const check = wanted.get(file), tests = file ? changedTests(file) : '';
        wanted.delete(file);
        const save = (line: string) => {
          // The package writes this line itself, above the worker's text, for a launch without its own check.
          const add = (text: any) => typeof text === 'string' ? text.replace(/^Check: none$/m, () => line + tests) : text;
          pi.sendMessage({...report, content: add(report.content), details: {...report.details as any, resultContent: add(resultContent)}}, {triggerTurn: false});
        };
        const deliver = (line: string) => {
          save(line);
          if (context.isIdle()) wake();
          else wakeWhenIdle();
        };
        if (!check) return deliver('Check: none');
        if (report.customType !== 'subagent_result' || exitCode !== 0 || errorMessage || cancellation)
          return deliver('Check: skipped (the worker did not finish its task)');
        const stop = new AbortController();
        checking.set(file, () => { stop.abort(); save('Check: error (stopped before it finished: Pi quit, reloaded or changed conversation)'); });
        void (async () => {
          // Judged again: a link, the rules or /automode may have changed while the worker ran.
          const allowed = await mayRun(check.run, context);
          if (stop.signal.aborted) return;
          const line = allowed ? await verdict(library, check, stop.signal) : 'Check: error (not run: the command would need review now)';
          if (!stop.signal.aborted && checking.delete(file)) deliver(line);
        })();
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
        const {parameters} = tool, {accept: _theirs, ...properties} = parameters.properties;
        // One tool for both, so resuming passes the same approval as launching.
        pi.registerTool({
          ...tool,
          parameters: {...parameters, properties: {...properties, resume: {type: 'string', description:
            'ID or session file of your own ended worker. Reopens its session with this task, in its original role and last model. ' +
            'Give the same agent, and no model or thinking.'},
            ...library && {accept: {type: 'object', additionalProperties: false, required: ['run'], description:
              'After the worker ends, the host itself runs this command here. Its exit status alone decides the Check line of the result. ' +
              'Only a plain test command that bash would run without approval.', properties: {
                run: {type: 'string', minLength: 1}, timeoutSec: {type: 'integer', minimum: 1, maximum: 3600, description: 'Default 600'}}}}}},
          async execute(id: string, {accept, ...params}: Request, signal: unknown, update: unknown, ctx: ExtensionContext) {
            const want = (file?: string) => { if (file && accept) wanted.set(file, {...accept, cwd: ctx.cwd}); };
            if (params.resume === undefined) {
              const result = await tool.execute(id, params, signal, update, ctx);
              want(result.details?.sessionFile);
              return result;
            }
            const {file, agent, model, thinking} = resumable(ctx, params); // Again: approval takes time.
            if (model !== params.model || thinking !== params.thinking) throw Error('its model or effort changed after the review. Try again');
            rmSync(file + '.exit', {force: true}); // Left if a Lead died before reading it. It is not the next run's result.
            opening.add(file);
            wanted.delete(file);
            want(file);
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
