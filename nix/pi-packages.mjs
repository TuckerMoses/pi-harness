// Lay out the owner's Pi packages for ordinary discovery. Runs only in the Nix build sandbox:
// no network, no home, no credentials. Pi itself resolves each manifest and loads the result
// beside the managed extensions. Pi refuses to start at all when an extension fails to load or
// two register the same tool or flag, so that must fail here, before a switch.
// With a third argument, the owner's agent directory, it builds nothing: it checks a built tree
// against the extensions that are only there (see check).
import { spawnSync } from 'node:child_process';
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, readlinkSync, symlinkSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, relative } from 'node:path';

const [spec, out, agent] = process.argv.slice(2);
const { pi, packages, extensions = {}, reserved = [] } = JSON.parse(readFileSync(spec, 'utf8'));
const { DefaultPackageManager, SettingsManager, loadSkills } =
  await import(`${pi}/lib/node_modules/pi-monorepo/dist/index.js`);

const kinds = ['extensions', 'skills', 'prompts', 'themes'];
const json = file => JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
const die = message => { console.error('pi-pkg: ' + message); process.exit(1); };
const link = (target, path) => { mkdirSync(dirname(path), { recursive: true }); symlinkSync(target, path); };

// Pi lets an extension replace a built-in tool, and roles and permission rules know tools by name.
const taken = Object.fromEntries([
  ...['read', 'ls', 'grep', 'find', 'edit', 'write', 'bash', 'powershell'].map(tool => [tool, "which would replace Pi's own"]),
  ...reserved.map(tool => [tool, 'a name the harness keeps for its own tool']),
]);
// What Pi loads in place of a package's extension. Pi finds it in workers too, so it does nothing
// there. It also holds for tools registered later than the build can see.
const shim = (label, path) => `// Written by pi-pkg for ${label}.
const taken = ${JSON.stringify(taken)};
export default async pi => {
  const { PI_HERDR_AGENTS_SESSION, PI_SUBAGENT_AGENT, PI_SUBAGENT_CHILD } = process.env;
  if (PI_HERDR_AGENTS_SESSION || PI_SUBAGENT_AGENT || PI_SUBAGENT_CHILD) return;
  const module = await import(${JSON.stringify(path)});
  const load = module.default ?? module;
  if (typeof load !== 'function') throw Error('it does not export a valid factory function');
  await load({ ...pi, registerTool(tool) {
    if (Object.hasOwn(taken, tool.name)) throw Error(${JSON.stringify(label)} + ' registers the tool ' + tool.name + ', ' + taken[tool.name]);
    pi.registerTool(tool);
  } });
};
`;

// A throwaway home with every extension Home Manager will link.
function stage() {
  const home = mkdtempSync(join(process.env.TMPDIR, 'probe-'));
  const dir = join(home, '.pi/agent/extensions');
  for (const [name, source] of Object.entries(extensions)) link(source, join(dir, name));
  link(join(out, 'extensions'), join(dir, 'pi-packages'));
  // Nothing of the owner's environment, so no keys and no terminal to act on.
  const start = (...args) => spawnSync(`${pi}/bin/pi`, [...args, '--no-session'], {
    cwd: home, env: { HOME: home, TMPDIR: home, PATH: process.env.PATH, PI_OFFLINE: '1' },
    encoding: 'utf8', timeout: 60000, killSignal: 'SIGKILL', input: '',
  });
  const clean = text => text.replaceAll(dir + '/', '').replaceAll('pi-packages/', '');
  const refuse = (run, message) => {
    const lines = clean(run.stderr ?? '').split('\n').filter(Boolean);
    const errors = lines.filter(line => /failed to load|conflicts with/i.test(line));
    for (const line of errors.length ? errors : lines.slice(-5)) console.error('pi-pkg: ' + line);
    die(message);
  };
  return { home, dir, start, clean, refuse };
}

// The owner's own extensions: placed by hand, or named in Pi's settings. Read what Pi would load,
// then load the same files where they are, with an empty home. Copies nothing of the owner's.
async function check() {
  if (!json(join(out, 'extensions/package.json')).pi.extensions.length) return;
  const file = join(agent, 'settings.json');
  const settings = existsSync(file) ? json(file) : {};
  const { home, start, refuse } = stage();
  // Resolving may ask npm where global packages are. Install nothing and leave no logs.
  Object.assign(process.env, { PI_OFFLINE: '1', npm_config_cache: join(home, 'npm'), npm_config_update_notifier: 'false' });
  const manager = new DefaultPackageManager({ cwd: home, agentDir: agent,
    settingsManager: SettingsManager.inMemory(settings, { projectTrusted: false }) });
  const found = await manager.resolve();
  for (const entry of settings.packages ?? []) {
    const source = entry.source ?? entry;
    if (entry.autoload !== false && manager.parseSource(source).type !== 'local'
      && !kinds.some(kind => found[kind].some(r => r.metadata.source === source)))
      die(`cannot check ${source}: it is in Pi's settings but not installed. Start Pi once to install it, or remove it there`);
  }
  const root = join(agent, 'extensions'), linked = [...Object.keys(extensions), 'pi-packages'];
  const managed = path => {
    const parts = relative(root, path).split('/');
    if (parts[0] === '..') return false;
    return parts.some((_, n) => {
      const name = parts.slice(0, n + 1).join('/'), info = lstatSync(join(root, name));
      // The switch replaces or removes what the last one linked.
      return linked.includes(name)
        || (info.isSymbolicLink() && /^\/nix\/store\/[^/]+-home-manager-files\//.test(readlinkSync(join(root, name))));
    });
  };
  const own = found.extensions.filter(r => r.enabled && !managed(r.path)).map(r => r.path);
  if (!own.length) return;
  // The settings can also turn linked extensions off. Carry only that.
  const off = (settings.extensions ?? []).filter(entry => /^[!+-]/.test(entry)).map(entry => entry.replaceAll(agent + '/', ''));
  writeFileSync(join(home, '.pi/agent/settings.json'), JSON.stringify({ extensions: off }));
  // --help loads every extension and reports what would stop Pi, but starts no session.
  const run = start('--help', ...own.flatMap(path => ['-e', path]));
  if (run.status !== 0 || /^Error: (Failed to load extension|Extension) "/m.test(run.stderr))
    refuse(run, 'Pi would not start with this set of packages and your own extensions');
}
if (agent) {
  await check().catch(error => die('cannot check your own extensions: ' + error.message));
  process.exit(0);
}

for (const kind of kinds) mkdirSync(join(out, kind), { recursive: true });

// Start ordinary Pi once with an empty home and report the tools each package registers.
function probe() {
  const { home, dir, start, clean, refuse } = stage();
  const report = join(home, 'report.json');
  // resources_discover follows every session_start handler, so late tools are registered too.
  writeFileSync(join(dir, 'report.js'), `import { writeFileSync } from 'node:fs';
export default pi => pi.on('resources_discover', () => {
  writeFileSync(${JSON.stringify(report)}, JSON.stringify(pi.getAllTools().map(t => [t.name, t.sourceInfo.path])));
  process.exit(0);
});`);
  const run = start('--mode', 'rpc');
  // The shim's own refusal, from loading or from a later event.
  const [refusal] = /[^\s"]+ [^\s"]+ registers the tool \S+, (which would replace Pi's own|a name the harness keeps for its own tool)/
    .exec((run.stderr ?? '') + (run.stdout ?? '')) ?? [];
  if (refusal) die(refusal);
  if (!existsSync(report)) refuse(run, 'Pi would not start with this set of packages');
  // An error after loading does not stop Pi. It may only need the owner's configuration.
  const failures = (run.stdout ?? '').split('\n').filter(line => line.startsWith('{')).map(line => JSON.parse(line))
    .filter(event => event.type === 'extension_error');
  const within = (name, path) => (path ?? '').startsWith(join(dir, 'pi-packages', name) + '/');
  return name => ({
    tools: json(report).filter(([, path]) => within(name, path)).map(([tool]) => tool),
    errors: failures.filter(event => within(name, event.extensionPath)).map(event => clean(String(event.error))),
  });
}

const all = {}, entries = [], prompts = new Map();
for (const { name, version, root } of packages) {
  if (!existsSync(join(root, 'package.json'))) die(`${name} ${version} was not installed by npm`);
  const manifest = json(join(root, 'package.json')).pi ?? {};
  const warnings = [];
  for (const [key, value] of Object.entries(manifest)) {
    if (kinds.includes(key)) {
      if (!Array.isArray(value) || value.some(v => typeof v !== 'string')) warnings.push(`pi.${key} is not a list of paths; Pi ignores it`);
      else for (const path of value)
        if (!/^[!+-]|[*?]/.test(path) && !existsSync(join(root, path))) warnings.push(`declares ${path}, which it does not contain`);
    } else if (!['changelogPath', 'image', 'video'].includes(key)) warnings.push(`declares pi.${key}, which Pi does not load`);
  }
  const manager = new DefaultPackageManager({ cwd: out, agentDir: out, settingsManager: SettingsManager.inMemory() });
  const found = await manager.resolveExtensionSources([root], { temporary: true });
  const files = Object.fromEntries(kinds.map(kind => [kind, found[kind].filter(r => r.enabled).map(r => r.path)
    .filter(path => {
      const inside = !relative(root, path).startsWith('..') && path !== root;
      // Without a manifest or the usual directories, Pi would try the package root as an extension.
      if (!inside && path !== root) warnings.push(`declares ${path}, which is outside the package`);
      return inside;
    })]));
  if (!kinds.some(kind => files[kind].length))
    die(`${name} ${version} is not a Pi package: it has no extensions, skills, prompts or themes`);

  for (const path of files.extensions) {
    const entry = `${name}/${relative(root, path)}`.replace(/(?<!\.[jt]s)$/, '.js');
    mkdirSync(dirname(join(out, 'extensions', entry)), { recursive: true });
    writeFileSync(join(out, 'extensions', entry), shim(`${name} ${version}`, path));
    entries.push('./' + entry);
  }
  const folder = join(out, 'skills', name.replace('/', '+'));
  const skills = files.skills.map(path => {
    const single = basename(path) !== 'SKILL.md';
    const label = single ? basename(path, '.md') : basename(dirname(path));
    let target = join(folder, label);
    for (let n = 2; existsSync(target); n++) target = join(folder, `${label}-${n}`);
    // A single-file skill is found only at the top of a skills directory, so give it its own.
    if (single) link(path, join(target, 'SKILL.md')); else link(dirname(path), target);
    return target;
  });
  const loaded = loadSkills({ cwd: out, agentDir: out, skillPaths: skills, includeDefaults: false });
  warnings.push(...loaded.diagnostics.map(d => `skill ${relative(folder, d.path ?? folder)}: ${d.message}`));
  for (const path of files.prompts) {
    const command = basename(path);
    if (prompts.has(command)) die(`the prompt /${basename(path, '.md')} comes from both ${prompts.get(command)} and ${name}`);
    prompts.set(command, name);
    link(path, join(out, 'prompts', command));
  }
  const themes = [];
  files.themes.forEach((path, n) => {
    try {
      const { name: label } = json(path);
      if (typeof label !== 'string') throw Error('it has no name');
      themes.push(label);
    } catch (error) { warnings.push(`theme ${basename(path)}: ${error.message}`); }
    link(path, join(out, 'themes', `${name.replace('/', '+')}-${n}-${basename(path)}`));
  });
  all[name] = { version, tools: [], skills: loaded.skills.map(s => s.name), prompts: files.prompts.map(p => basename(p, '.md')),
    themes, extensions: files.extensions.map(p => relative(root, p)), warnings };
}
writeFileSync(join(out, 'extensions/package.json'), JSON.stringify({ name: 'pi-packages', pi: { extensions: entries } }));
if (entries.length) {
  const results = probe();
  for (const [name, own] of Object.entries(all)) {
    const { tools, errors } = results(name);
    own.tools = tools;
    own.warnings.push(...errors.map(error => 'error in an empty home: ' + error));
  }
}
writeFileSync(join(out, 'resources.json'), JSON.stringify(all, null, 2) + '\n');
