// Agent shell commands under bubblewrap: files are readable except logins and saved
// conversations, writable only where listed, without sudo, desktop services or other
// processes. For mistakes and unreviewed test code, not a determined attacker.
import { execFileSync } from 'node:child_process';
import { existsSync, lstatSync, mkdirSync, readdirSync, readFileSync, readlinkSync, realpathSync, statSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join, relative, resolve } from 'node:path';
import { createBashToolDefinition, type ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { analyzeBash } from '@analysis@';
import { routine } from '@routine@';

const boundary: {bwrap: string; shell: string; git: string; empty: string; writable: string[]; hidden: string[];
  login: string[]; outside: string[]} = JSON.parse(readFileSync('@boundary@', 'utf8'));
const github = '~/.config/gh';
const hidden = [github, ...['ssh', 'gnupg', 'aws', 'azure', 'kube', 'docker', 'codex', 'netrc', 'git-credentials', 'npmrc', 'pypirc',
  'claude.json', 'claude/.credentials.json', 'claude/projects', 'claude/history.jsonl', 'claude/file-history', 'claude/paste-cache',
  'claude/backups', 'pi/agent/auth.json', 'pi/agent/models.json', 'pi/agent/mcp-oauth', 'pi/agent/sessions', 'pi/agent/claude-bridge',
  'config/pi-harness', 'config/herdr', 'config/git/credentials', 'config/gcloud', 'config/google-chrome', 'config/chromium', 'mozilla',
  'cargo/credentials.toml', 'bash_history', 'zsh_history', 'local/share/atuin', 'local/share/keyrings'].map(name => '~/.' + name),
  ...boundary.hidden];

const quote = (text: string) => `'${text.replaceAll("'", `'\\''`)}'`;
const under = (path: string, parent: string) => !/^\.\.(?:\/|$)/.test(relative(parent, path));
const expand = (path: string) => path === '~' || path.startsWith('~/') ? homedir() + path.slice(1) : path;
function real(path: string) {
  try { return realpathSync(path); }
  catch (error) { if (!['ENOENT', 'ENOTDIR', 'ELOOP', 'EACCES'].includes((error as NodeJS.ErrnoException).code!)) throw error; }
}
// The real path, unless a step on the way, such as a link in the middle, lies in one of these directories.
function follow(path: string, areas: string[]) {
  let at = '/', links = 0;
  const rest = path.split('/');
  while (rest.length) {
    const next = join(at, rest.shift()!);
    if (areas.some(area => under(next, area))) return;
    let link;
    try { link = lstatSync(next).isSymbolicLink() && readlinkSync(next); } catch { return; }
    if (!link) { at = next; continue; }
    if (++links > 40) return;
    rest.unshift(...link.split('/'));
    if (link.startsWith('/')) at = '/';
  }
  return at;
}
// The program that a login or outside command names, if agent commands cannot replace it.
function locate(name: string, path: string, areas: string[]) {
  for (const file of name.includes('/') ? [name] : path.split(':').map(dir => join(dir, name))) {
    const found = file.startsWith('/') && follow(file, areas);
    if (found && statSync(found).isFile() && statSync(found).mode & 0o111) return found;
  }
}

// What a command may use. Anything unusual or unparsed gets nothing extra. Bash always asks,
// and nothing that automode.ts treats as routine is accepted, so whatever runs here was reviewed.
const shape = /^(?:script:1|node:Statement:foreground:0|node:AndOr:&&(?:,&&)*|node:Pipeline:plain:plain:\|(?:,\|)*|node:Command:0:\d+|redirect:.*:file)$/;
const trim = /^(?:(?:head|tail)(?: -n)?(?: -?\d+)?|cat|wc(?: -[lwc]+)?)$/;
const remote = /^git(?: --no-pager| -C (?!-)\S+)* (?:push|fetch|pull|clone)(?: |$)/;
export function access(command: string, program: (name: string) => string | undefined): 'none' | 'login' | {outside: string} {
  const {errors, structure, redirects, commands} = analyzeBash(command);
  if (errors.length || !commands.length || /[^\P{Cc}\n\t]/u.test(command) || !structure.every(token => shape.test(token)) ||
      commands.some(c => c.dynamic || c.argTexts.some(text => /[*?[{]/.test(text) && !/^(?:'[^']*'|"[^"]*")$/.test(text))) ||
      redirects.some(r => r.targetDynamic || r.variableName || !(r.operator === '>&' ? /^[12]$/ : /^\/dev\/null$/).test(r.target ?? ''))) return 'none';
  // The name as written: Bash does not expand a quoted '~/example'.
  const name = (c: typeof commands[0]) => c.text.split(' ')[0];
  const listed = (c: typeof commands[0], names: string[]) => names.some(entry => expand(entry) === expand(name(c)));
  const unreviewed = (c: typeof commands[0]) => /^(?:timeout|nice|time|stdbuf)$/.test(c.words[0]) ||
    routine.test(c.raw) || routine.test(c.words.join(' '));
  if (listed(commands[0], boundary.outside)) {
    const [c] = commands, path = commands.length === 1 && !redirects.length && !unreviewed(c) && program(expand(name(c)));
    return path ? {outside: `exec -a ${quote(expand(name(c)))} ${quote(path)}${c.raw.slice(name(c).length)}`} : 'none';
  }
  // A quoted word with spaces stays one word: git -C 'x push' status is not a push.
  const line = (words: string[]) => words.map(word => word.replace(/\s/g, '_')).join(' ');
  // A listed path is the owner's choice. A bare name must not find an agent's file.
  const login = (c: typeof commands[0]) => !unreviewed(c) && (name(c).includes('/') || !!program(name(c))) &&
    (c.words[0] === 'gh' || remote.test(line(c.words)) || listed(c, boundary.login));
  return commands.some(login) && commands.every(c => login(c) || ['cd', 'git'].includes(c.words[0]) || trim.test(line(c.words)))
    ? 'login' : 'none';
}

// The loader or Bash would run these before the sandbox starts.
const startup = /^(?:LD_.*|GLIBC_TUNABLES|GCONV_PATH|BASH_ENV|ENV|BASH_FUNC_.*|SHELLOPTS|BASHOPTS|PS4)$/;

// A linked worktree commits into another directory. An agent can write the .git file that
// names it, so accept only a repository that names this worktree in return.
function gitData(cwd: string) {
  try {
    const env = Object.fromEntries(Object.entries(process.env).filter(([name]) => !name.startsWith('GIT_') && !startup.test(name)));
    const [own, common, top] = execFileSync(boundary.git, ['-C', cwd, 'rev-parse', '--path-format=absolute', '--git-dir',
      '--git-common-dir', '--show-toplevel'], {env, encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'ignore']}).split('\n');
    const link = join(top, '.git');
    const linked = own === common ? lstatSync(link).isDirectory() && link === common : dirname(own) === join(common, 'worktrees') &&
      realpathSync(resolve(own, readFileSync(join(own, 'gitdir'), 'utf8').trim())) === realpathSync(link);
    return under(cwd, top) && linked ? [common] : [];
  } catch { return []; } // Not a repository, or not this one's.
}

function writable(cwd: string, git: string[]) {
  const home = realpathSync(homedir());
  const listed = boundary.writable.map(name => {
    const path = resolve(expand(name)), target = real(path);
    if (target && target !== path) throw Error(`Nothing ran: native.sandbox.writable lists ${name}, which is or passes through ` +
      `a symbolic link to ${target}. The owner must list the real path instead.`);
    return target;
  });
  // An agent could replace a parent of these with a link, to make its target writable.
  const own = [cwd, '/tmp'].filter(path => real(path) === path);
  return [...new Set([...own, ...git, ...listed])].sort().filter((path): path is string =>
    !!path && !under(home, path) && !['/run', '/dev', '/proc', '/sys'].some(system => under(path, system)));
}

function contain(command: string, cwd: string, login: boolean, areas: string[], git: string[], conversations: string[]) {
  const bind = (kind: string, paths: (string | undefined)[]) => paths.flatMap(path => path ? [kind, path, path] : []);
  // A read-only mount does not stop connections to a socket, so these are hidden.
  const run = !existsSync('/run') ? [] : ['--tmpfs', '/run',
    ...['current-system', 'booted-system', 'opengl-driver', 'opengl-driver-32'].map(name => '/run/' + name)
      .flatMap(path => existsSync(path) ? ['--symlink', realpathSync(path), path] : []),
    ...bind('--ro-bind', ['/run/nscd', '/etc/resolv.conf', '/nix/var/nix/daemon-socket/socket'].map(real)
      .filter(path => path && under(path, '/run'))),
    '--perms', '0700', '--dir', `/run/user/${process.getuid!()}`];
  const rooms = readdirSync('/tmp').filter(name => /^(?:cc-socks|\.(?:X11|ICE)-unix|atuin-.*|tmux-\d+|ssh-.*)$/.test(name))
    .map(name => join('/tmp', name));
  const covered = [...hidden.map(expand).filter(path => !login || path !== expand(github)), ...rooms, ...conversations].map(real)
    .filter(path => path !== undefined).sort().filter((path, i, all) => !all.slice(0, i).some(above => under(path, above)));
  // Outside, Pi runs its compiled extensions and Git its hooks from here. They must exist to be protected.
  const code = [join(process.env.XDG_CACHE_HOME || join(homedir(), '.cache'), 'pi'), ...git.map(path => join(path, 'hooks'))];
  for (const path of code) try { mkdirSync(path, {recursive: true}); } catch { /* Then nothing else can create it either. */ }
  const variables = [...(process.env.LD_LIBRARY_PATH ? ['--setenv', 'LD_LIBRARY_PATH', process.env.LD_LIBRARY_PATH] : []),
    ...(areas.some(area => under(tmpdir(), area)) ? [] : ['--setenv', 'TMPDIR', '/tmp'])];
  // No --die-with-parent: a server left in the background outlives its command, as without a sandbox.
  // An agent may have made any of these a link to /run or /dev, so those are covered afterwards.
  return [boundary.bwrap, '--ro-bind', '/', '/', ...bind('--bind', areas),
    ...bind('--ro-bind', [...code, ...(login ? [expand(github)] : [])].map(real)), '--dev', '/dev',
    ...bind('--dev-bind-try', readdirSync('/dev').filter(name => /^(?:kvm|dri|nvidia.*)$/.test(name)).map(name => '/dev/' + name)),
    '--proc', '/proc', ...run, ...variables,
    ...covered.flatMap(path => statSync(path).isDirectory() ? ['--tmpfs', path, '--remount-ro', path] : ['--ro-bind', boundary.empty, path]),
    '--unshare-user', '--unshare-pid', '--unshare-ipc', '--chdir', cwd, '--', boundary.shell, '-c', command];
}

const secret = /(?:^|_)(?:TOKEN|SECRETS?|PASS|PASSWORD|PASSWD|PASSPHRASE|CREDENTIALS?|KEY|APIKEY|PAT|AUTH|COOKIE)(?:_|$)/i;
const session = /^(?:SSH|GPG|HC|HERDR|DBUS|GIT_CONFIG_(?:KEY|VALUE))_|^(?:GIT_CONFIG_COUNT)$|^(?:DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|TMUX)$/;
const carries = /access-tokens|:\/\/[^/\s@]+:[^/\s@]+@/; // NIX_CONFIG, proxy and database URLs.

export default function sandbox(pi: ExtensionAPI) {
  const list = (names: string[]) => names.join(', ');
  let saved = ''; // The default session directory, or the configured one.
  pi.on('session_start', (_, ctx) => { saved = ctx.sessionManager.getSessionDir(); });
  const tool = createBashToolDefinition(process.cwd(), {shellPath: boundary.shell, spawnHook({command, cwd, env}) {
    // An error here means that nothing runs. Never fall back to a plain shell.
    const git = gitData(cwd), areas = writable(cwd, git);
    const allowed = access(command, name => locate(name, env.PATH ?? '', areas));
    const conversations = [saved, env.PI_SESSION_FILE ?? ''].filter(Boolean);
    if (saved && under(cwd, real(saved) ?? saved)) throw Error('Nothing ran: the session directory contains the working directory, so it cannot be hidden.');
    const keep = (rule: (name: string, value: string) => boolean) =>
      Object.fromEntries(Object.entries(env).filter(([name, value]) => !startup.test(name) && rule(name, value ?? '')));
    const trusted = {PATH: (env.PATH ?? '').split(':').filter(dir => dir.startsWith('/') && follow(dir, areas)).join(':')};
    if (typeof allowed === 'object') return {command: allowed.outside, cwd, env: {...keep(() => true), ...trusted}};
    const login = allowed === 'login';
    return {cwd, command: 'exec ' + contain(command, cwd, login, areas, git, conversations).map(quote).join(' '), env: {...keep((name, value) =>
      (login && /^(?:GH|GITHUB)_TOKEN$/.test(name)) || !(secret.test(name) || session.test(name) || carries.test(value))), ...login ? trusted : {}}};
  }});
  pi.registerTool({...tool, promptGuidelines: [...tool.promptGuidelines ?? [],
    `bash runs in a sandbox. It can write only to the working directory, its Git data and ${list(['/tmp', ...boundary.writable])}. sudo, ` +
    'logins, saved conversations, desktop services and processes started by earlier commands are unavailable. The network works.',
    `GitHub access works only for ${list(['git push/fetch/pull/clone', 'gh', ...boundary.login])}, alone or joined by && with cd or other git commands.` +
    (boundary.outside.length ? ` These run outside the sandbox, but only as a single plain command: ${list(boundary.outside)}.` : ''),
    'If a command needs another directory or service, do not work around the sandbox. Name what is needed in your reply. ' +
    'Output that starts with "bwrap:" means the sandbox did not start and nothing ran: report it.']});
}
