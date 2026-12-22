// When each model compacts, saved in Pi's own per-model settings. Independent of roles.
import { getAgentDir, SettingsManager, type ExtensionAPI, type ExtensionContext } from '@earendil-works/pi-coding-agent';

const models: Record<string, string> = JSON.parse('@models@');
// Defaults. Judgment, not a measured optimum: a 1M window without re-reading all of it.
const suggested: Record<string, number> = { opus: 350_000, sonnet: 350_000 };
const usage = 'Use /autocompact, /autocompact MODEL 350k or /autocompact MODEL reset';
// Pi lists every file ever touched after each summary. In a long session that alone
// reaches many thousands of tokens on every request. The summary names what matters.
const trim = (summary: string) =>
  summary.replace(/\n*<(read|modified)-files>\n[\s\S]*?\n<\/\1-files>/g, list => list.length > 2000 ? '' : list);
const worker = () => process.env.PI_HERDR_AGENTS_SESSION || process.env.PI_SUBAGENT_AGENT;
const short = (n: number) => n >= 1e6 ? `${+(n / 1e6).toFixed(2)}M` : `${Math.round(n / 1000)}k`;

export default function autocompact(pi: ExtensionAPI) {
  const open = (ctx: ExtensionContext) => SettingsManager.create(ctx.cwd, getAgentDir(), { projectTrusted: false });
  const find = (ctx: ExtensionContext, name: string) => {
    const [provider, id] = (models[name] ?? '').split('/');
    return id ? ctx.modelRegistry.find(provider, id) : undefined;
  };

  function list(ctx: ExtensionContext) {
    const settings = open(ctx);
    const rows = Object.keys(models).flatMap(name => {
      const model = find(ctx, name);
      if (!model) return [];
      const at = model.contextWindow - settings.getCompactionReserveTokens(model);
      const hint = suggested[name] && at !== suggested[name] && suggested[name] < model.contextWindow
        ? ` (default ${short(suggested[name])})` : '';
      return [`${name}: compacts at ${short(at)} of ${short(model.contextWindow)}${hint}`];
    });
    return [...rows, usage].join('\n');
  }

  // Pi's own lock and file format. Read inside the lock so other settings survive.
  function write(settings: SettingsManager, name: string, reserve: number | undefined, fill = false) {
    let changed = false;
    (settings as any).storage.withLock('global', (current?: string) => {
      const data = JSON.parse(current || '{}');
      const overrides = (data.compaction ??= {}).modelOverrides ??= {};
      const entry = overrides[models[name]] ??= {};
      if (fill && entry.reserveTokens !== undefined) return undefined;
      if (reserve === undefined) delete entry.reserveTokens;
      else entry.reserveTokens = reserve;
      if (!Object.keys(entry).length) delete overrides[models[name]];
      if (!Object.keys(overrides).length) delete data.compaction.modelOverrides;
      changed = true;
      return JSON.stringify(data, null, 2);
    });
    return changed;
  }

  pi.on('context', event => ({
    messages: event.messages.map(m => m.role === 'compactionSummary' ? { ...m, summary: trim(m.summary) } : m),
  }));
  pi.on('session_before_compact', ({ preparation }) => {
    // Pi summarizes from this same object.
    if (preparation.previousSummary) preparation.previousSummary = trim(preparation.previousSummary);
    // In the middle of a turn, Pi summarizes that turn and the history before it in two blind
    // requests and joins the texts, which can contradict each other. Send one, in order.
    if (preparation.isSplitTurn) {
      preparation.messagesToSummarize = [...preparation.messagesToSummarize, ...preparation.turnPrefixMessages];
      preparation.turnPrefixMessages = [];
      preparation.isSplitTurn = false;
    }
  });

  // Without a saved limit Pi would fill the whole window. Never replace the operator's.
  pi.on('session_start', (_, ctx) => {
    if (worker()) return;
    try {
      const settings = open(ctx);
      const saved = settings.getGlobalSettings().compaction?.modelOverrides ?? {};
      const added = Object.keys(suggested).filter(name => {
        const window = find(ctx, name)?.contextWindow ?? 0;
        return window > suggested[name] && saved[models[name]]?.reserveTokens === undefined &&
          write(settings, name, window - suggested[name], true);
      });
      if (added.length) ctx.ui.notify(`Set the compaction limit: ${added.map(name =>
        `${name} ${short(suggested[name])}`).join(', ')}. Run /reload to use it in this session.`, 'info');
    } catch (error) { ctx.ui.notify(`Compaction limits not set: ${error}`, 'warning'); }
  });

  function save(ctx: ExtensionContext, name: string, value: string) {
    const model = find(ctx, name);
    if (!model) throw Error(`Unknown or unavailable model. Choose: ${Object.keys(models).filter(m => find(ctx, m)).join(', ')}`);
    const settings = open(ctx);
    const window = model.contextWindow;
    let limit: number | undefined;
    if (value === 'reset') limit = suggested[name] < window ? suggested[name] : undefined;
    else {
      const match = /^(\d+(?:\.\d+)?)([km]?)$/i.exec(value);
      if (!match) throw Error(usage);
      limit = Math.round(+match[1] * ({ k: 1e3, m: 1e6 }[match[2].toLowerCase()] ?? 1));
      // Leave room for the kept recent turns below, and one reply above.
      const low = settings.getCompactionKeepRecentTokens(model) + 20_000, high = window - 16_384;
      if (limit < low || limit > high) throw Error(`${name} accepts ${short(low)} to ${short(high)}`);
    }
    write(settings, name, limit === undefined ? undefined : window - limit);
    const at = window - open(ctx).getCompactionReserveTokens(model);
    ctx.ui.notify(`${name} now compacts at ${short(at)} of ${short(window)}`, 'info');
  }

  pi.registerCommand('autocompact', {
    description: 'Show or set when each model compacts: [MODEL 350k | MODEL reset]',
    getArgumentCompletions: prefix => {
      const [name, ...rest] = prefix.split(/\s+/);
      const words = rest.length ? (models[name] && rest.length === 1 ? ['350k', 'reset'].map(w => `${name} ${w}`) : []) : Object.keys(models);
      const items = words.filter(w => w.startsWith(prefix)).map(w => ({ value: w, label: w }));
      return items.length && !words.includes(prefix) ? items : null;
    },
    async handler(args, ctx) {
      const words = args.trim().split(/\s+/).filter(Boolean);
      try {
        if (!words.length) return ctx.ui.notify(list(ctx), 'info');
        if (words.length !== 2) throw Error(usage);
        if (worker() || !ctx.isIdle() || ctx.hasPendingMessages())
          throw Error('Change this between turns in a direct session');
        save(ctx, words[0], words[1]);
      } catch (error) { return ctx.ui.notify(String(error), 'error'); }
      await ctx.reload(); // The running session holds its own copy of the settings.
    },
  });
}
