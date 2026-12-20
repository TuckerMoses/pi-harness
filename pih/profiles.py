"""Resolve an entry role before starting Pi. No extension installers or provider fallback."""
import json
import os
import re
import subprocess
from pathlib import Path

PROFILES = json.loads(Path(__file__).with_name('profiles.json').read_text())
RUNTIME = json.loads(Path(os.environ['PIH_RUNTIME']).read_text())
BASE = ['--offline', '--no-extensions', '--no-mcp', '--no-skills', '--no-themes',
        '--no-prompt-templates', '--no-approve']


def route(text):
    text = text.lower()
    def has(words):
        return re.search(r'\b(' + words + r')\b', text)
    if has('review|audit') and not has('redesign|implement'):
        return 'reviewer'
    if has('trade-offs?|architecture|architect|design a schema'):
        return 'architect'
    if has('research|compare libraries|look up|check upstream'):
        return 'researcher'
    if has('how does|trace|locate|where is|find (all|every)'):
        return 'scout'
    if has('orchestrate|coordinate|full[- ]stack|end[- ]to[- ]end project') or (
        has('build|create|develop|implement|scaffold|start') and has('app|application|project|platform|service')
        and not has('button|page|sidebar|navbar|layout|css|prototype|frontend for')) or (
        has('frontend|front.end|dashboard|ui') and has('backend|database|back.end|migrations?')):
        return 'orchestrator'
    if has('frontend|front.end|ui|css|layout|dashboard|mobile|navigation|navbar|button|sidebar|responsive|redesign|landing page'):
        return 'frontend'
    if has('write tests?|regression tests?|test coverage'):
        return 'tester'
    if has('fix|implement|build|debug|refactor|patch|failing|compile|repair'):
        return 'engineer'
    return 'general'


def resolve(role, model=None, packages=(), effort=None):
    role = PROFILES['aliases'].get(role, role)
    if role not in PROFILES['roles']:
        raise ValueError(f'unknown role: {role}')
    spec = PROFILES['roles'][role]
    model = model or spec['model']
    model = PROFILES['models'].get(model, model)
    if not re.fullmatch(r'[a-z0-9.-]+/[a-zA-Z0-9._-]+', model):
        raise ValueError('model must be an alias or exact provider/id')
    tools = [tool for cap in spec['capabilities'] for tool in PROFILES['capabilities'][cap]]
    selected = []
    for package in packages:
        binding = PROFILES['packages'].get(package)
        if not binding or role not in binding['roles']:
            raise ValueError(f'{package} is not registered for {role}')
        if package in selected or (binding['kind'] == 'delegation' and any(
                PROFILES['packages'][k]['kind'] == 'delegation' for k in selected)):
            raise ValueError('duplicate or conflicting package')
        selected.append(package)
        tools.extend(binding.get('tools', []))
    return dict(role=role, model=model, effort=effort or spec['effort'], packages=selected,
                tools=tools, prompt=spec['prompt'], children=spec.get('children', []))


def variants(base, *, model=None, effort=None, add=None, remove=None, replace=None):
    """Change a single axis without editing or activating the base profile."""
    selected = [v for v in (model, effort, add, remove, replace) if v is not None]
    if not selected:
        return [base]
    if len(selected) != 1 or not selected[0]:
        raise ValueError('choose exactly one nonempty change')
    packages = list(base['packages'])
    if add:
        packages.append(add)
    if remove:
        if remove not in packages:
            raise ValueError('package to remove is not selected')
        packages.remove(remove)
    if replace:
        old, sep, new = replace.partition('=')
        if not sep or old not in packages or not new:
            raise ValueError('replace an enabled package with OLD=NEW')
        packages[packages.index(old)] = new
    other = resolve(base['role'], model or base['model'], packages, effort or base['effort'])
    if other == base:
        raise ValueError('comparison must change the configuration')
    return [base, other]


def command(profile):
    provider, model = profile['model'].split('/', 1)
    cmd = [RUNTIME['pi'], *BASE, '--provider', provider, '--model', model,
           '--thinking', profile['effort'], '--append-system-prompt', profile['prompt']]
    if profile['tools']:
        cmd += ['--tools', ','.join(profile['tools'])]
    else:
        cmd += ['--no-tools']
    for package in profile['packages']:
        kind = PROFILES['packages'][package]['kind']
        if kind == 'lab':
            if provider != 'fixture':
                raise ValueError(f'{package} is restricted to isolated fixture tests')
            cmd += ['-e', os.environ['TEST_' + package.upper()]]
        elif kind in ('prompt', 'skill'):
            cmd += ['--skill' if kind == 'skill' else '--append-system-prompt', RUNTIME['extensions'][package]]
        else:
            cmd += ['-e', 'builtin:' + package if kind == 'builtin' else RUNTIME['extensions'][package]]
    if provider == 'claude-bridge':
        cmd += ['-e', RUNTIME['extensions']['bridge']]
    return cmd


def subscription(profile, cwd, env):
    provider, model = profile['model'].split('/', 1)
    if provider != 'openai':
        raise ValueError('paused: no verified subscription + usage gate for ' + provider)
    agent = Path(env.get('PI_CODING_AGENT_DIR', Path(env['HOME']) / '.pi/agent'))
    if (agent / 'models.json').exists():
        raise ValueError('custom model overrides require review')
    def query(args):
        return subprocess.run([RUNTIME['pi'], *args], cwd=cwd, env=env, capture_output=True,
                              text=True, timeout=15, check=True).stdout
    try:
        status = json.loads(query(['auth', 'check', '--provider', provider, '--json', '--no-refresh']))
    except subprocess.CalledProcessError as exc:
        if exc.returncode not in (1, 2):
            raise
        raise ValueError('OpenAI login missing, invalid or expired; check the selected Pi agent directory') from None
    if status.get('status') != 'ready' or status.get('authType') != 'oauth':
        raise ValueError('requires a ready OpenAI subscription login; no API fallback')
    models = query([*BASE, '--list-models'])
    required = {model}
    if 'nicobailon' in profile['packages']:
        required.update(resolve(role)['model'].split('/', 1)[1] for role in profile['children'])
    available = {row.split()[1] for row in models.splitlines()
                 if len(row.split()) >= 2 and row.split()[0] == provider}
    if not required <= available:
        raise ValueError('model absent from catalog, refusing fuzzy match')


def team_profile():
    lead = resolve('lead', packages=['permissions', 'nicobailon'])
    lead['prompt'] += (' Planning pilot only. Ask before delegating. Use only named read-only workers in '
                       'this directory, with fresh context, no model, directory or tool overrides. '
                       'No external services. Return proposals, never claim changes were applied.')
    return lead


def team_environment(env):
    root = Path(env['HOME']) / '.local/share/pi-harness/team'
    if not (root / 'AGENTS.md').is_file():
        raise ValueError('missing managed team profile; enable the opt-in Home Manager module first')
    template = Path(RUNTIME['team'])
    for path in template.iterdir():
        if (root / path.name).resolve() != path.resolve():
            raise ValueError('team profile not linked to this build: ' + path.name)
    return {**env, 'PI_CODING_AGENT_DIR': str(root), 'PI_OFFLINE': '1'}
