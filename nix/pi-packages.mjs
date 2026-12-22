// Lay out the owner's Pi packages for ordinary discovery. Runs only in the Nix build sandbox:
// no network, no home, no credentials. Pi itself resolves each manifest and loads the result
// beside the managed extensions. Pi refuses to start at all when an extension fails to load or
// two register the same tool or flag, so that must fail here, before a switch.
import { spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, symlinkSync, writeFileSync } from 'node:fs';
import { basename, dirname, join, relative } from 'node:path';

const [spec, out] = process.argv.slice(2);
const { pi, packages, extensions = {}, reserved = [] } = JSON.parse(readFileSync(spec, 'utf8'));
const { DefaultPackageManager, SettingsManager, loadSkills } =
  await import(`${pi}/lib/node_modules/pi-monorepo/dist/index.js`);

const kinds = ['extensions', 'skills', 'prompts', 'themes'];
const json = file => JSON.parse(readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
const die = message => { console.error('pi-pkg: ' + message); process.exit(1); };
const link = (target, path) => { mkdirSync(dirname(path), { recursive: true }); symlinkSync(target, path); };
for (const kind of kinds) mkdirSync(join(out, kind), { recursive: true });

// Start ordinary Pi once with an empty home and report the tools each package registers.
function probe() {
  const home = mkdtempSync(join(process.env.TMPDIR, 'probe-'));
  const dir = join(home, '.pi/agent/extensions'), report = join(home, 'report.json');
  for (const [name, source] of Object.entries(extensions)) link(source, join(dir, name));
  link(join(out, 'extensions'), join(dir, 'pi-packages'));
  // resources_discover follows every session_start handler, so late tools are registered too.
  writeFileSync(join(dir, 'report.js'), `import { writeFileSync } from 'node:fs';
export default pi => pi.on('resources_discover', () => {
  writeFileSync(${JSON.stringify(report)}, JSON.stringify(pi.getAllTools().map(t => [t.name, t.sourceInfo.path])));
  process.exit(0);
});`);
  const run = spawnSync(`${pi}/bin/pi`, ['--mode', 'rpc', '--no-session'], {
    cwd: home, env: { HOME: home, TMPDIR: home, PATH: process.env.PATH, PI_OFFLINE: '1' },
    encoding: 'utf8', timeout: 60000, killSignal: 'SIGKILL', input: '',
  });
  const clean = text => text.replaceAll(dir + '/', '').replaceAll('pi-packages/', '');
  if (!existsSync(report)) {
    const lines = clean(run.stderr ?? '').split('\n').filter(Boolean);
    const errors = lines.filter(line => /failed to load|conflicts with/i.test(line));
    for (const line of errors.length ? errors : lines.slice(-5)) console.error('pi-pkg: ' + line);
    die('Pi would not start with this set of packages');
  }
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

  if (files.extensions.length) {
    link(root, join(out, 'extensions', name));
    entries.push(...files.extensions.map(path => `./${name}/${relative(root, path)}`));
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
    // The delegation tools register only when a session becomes Lead, so Pi cannot see this clash.
    const taken = tools.find(tool => reserved.includes(tool));
    if (taken) die(`${name} ${own.version} registers the tool ${taken}, which the harness already manages`);
    for (const tool of tools.filter(t => ['read', 'bash', 'edit', 'write', 'grep', 'find', 'ls'].includes(t)))
      own.warnings.push(`replaces Pi's own ${tool} tool, and gets the permission that tool has`);
    own.warnings.push(...errors.map(error => 'error in an empty home: ' + error));
  }
}
writeFileSync(join(out, 'resources.json'), JSON.stringify(all, null, 2) + '\n');
