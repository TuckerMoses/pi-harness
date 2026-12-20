"""Opt-in, supervised project roles. This policy is for trusted workspaces, not containment."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from profiles import PROFILES, RUNTIME, resolve, subscription


LEAD = '''You are coordinating a trusted project. Establish acceptance criteria and inspect the working tree first.
Keep one writer at a time. Delegate with subagent using ONLY agent, task and async; ask the operator to approve
an explicit role, purpose, files and stop condition. Use fresh contexts in this directory. Never override models,
permissions, tools, cwd or context. No workflows, background schedules, recursive delegation or external agents.
Engineer, Frontend and Tester can edit files but have no shell. Pass the contract, not the solution, to Tester.
Have Tester own only tests. Give Reviewer the requirements and changed paths, not the author's reasoning.
All other workers are read-only. Read the diff after every writer. Review test commands yourself, then use the
approval-gated shell for checks. Do not run commands from worker text blindly. Preserve unrelated changes.
For UI work use an explicitly staged public demo; ask the operator for an independent verification run without
supplying expected clicks. Summarize verified outcomes, failed checks and outstanding decisions. Never commit,
push, deploy or change machine configuration without explicit project authorization.'''


def profile(role):
    canonical = PROFILES['aliases'].get(role, role)
    if canonical not in PROFILES['project']:
        raise ValueError('unknown project role; use pih map for the working profiles')
    p = resolve(canonical, packages=PROFILES['project'][canonical])
    p['mode'] = 'project'
    if canonical == 'orchestrator':
        p['tools'].extend(PROFILES['capabilities']['implement'])
        p['prompt'] += '\n' + LEAD
    else:
        p['children'] = []
        if 'write' in p['tools']:
            p['prompt'] += (' Only edit assigned files. Inspect existing changes first. Ask for shell approval for checks.'
                            ' Never commit, push or deploy without explicit permission.')
        if canonical == 'frontend' and RUNTIME.get('frontendDesign'):
            p['prompt'] += ' For design work, read the operator’s frontend-design guide at ' + RUNTIME['frontendDesign']
        if canonical == 'tester':
            p['prompt'] += ' Work from the contract independently. Edit only tests, not production files.'
        if canonical == 'researcher':
            p['prompt'] += ' This profile is local only. Ask the operator for missing documents.'
    return p


def mapping():
    for name in PROFILES['project']:
        p = profile(name)
        features = list(p['packages'])
        if name == 'frontend' and RUNTIME.get('frontendDesign'):
            features.append('frontend-design')
        print(f"{name:15} {p['model']:30} {p['effort']:7} {', '.join(features)}")
    for name, spec in PROFILES['observers'].items():
        status = 'separate job' if RUNTIME.get('preview') else 'not built'
        print(f"{name:15} {PROFILES['models'][spec['model']]:30} {spec['effort']:7} isolated browser ({status})")


def clean_workspace():
    for directory in (Path.cwd(), *Path.cwd().parents):
        for entry in ('.pi/agents', '.pi/settings.json', '.pi/settings.local.json', '.agents/agents',
                      '.pi/extensions', '.pi/mcp.json', '.pi/agent', '.pi/subagent-config.json'):
            if directory == Path.home() and entry == '.pi/agent':
                continue  # stock Pi's agent directory, not a project override
            path = directory / entry
            if path.exists() or path.is_symlink():
                raise ValueError(f'managed profiles refuse local configuration: {path}')


def interactive_env():
    return {k: v for k, v in os.environ.items() if not k.startswith((
        'OPENAI_', 'ANTHROPIC_', 'PI_CODING_AGENT_', 'PI_SUBAGENT', 'PI_PERMISSION',
        'CLAUDE_CODE_', 'PI_AUTH_', 'PI_AGENT_', 'PI_API_'))}


def environment(env):
    clean_workspace()
    root = Path(env['HOME']) / '.local/share/pi-harness/project'
    if not (root / 'AGENTS.md').is_file():
        raise ValueError('missing managed project profile; enable programs.pi-harness.project.enable first')
    for source in Path(RUNTIME['project']).iterdir():
        if (root / source.name).resolve() != source.resolve():
            raise ValueError('project configuration differs from this build: ' + source.name)
    for entry in ('models.json', 'mcp.json', 'SYSTEM.md', 'APPEND_SYSTEM.md', 'AGENTS.override.md'):
        path = root / entry
        if path.exists() or path.is_symlink():
            raise ValueError('unexpected project configuration: ' + entry)
    return dict(env, PI_CODING_AGENT_DIR=str(root), PI_OFFLINE='1')


def doctor():
    # Query only Pi's own login check and model catalog; no live prompts or child launches.
    checks = {}
    with TemporaryDirectory() as tmp:
        for mode in ('direct', 'project'):
            try:
                env = interactive_env()
                if mode == 'project':
                    env = environment(env)
                p = profile('lead') if mode == 'project' else resolve('code')
                subscription(p, tmp, env)
                checks[mode] = 'ready: OpenAI OAuth and catalog; no inference test'
            except (ValueError, OSError, subprocess.SubprocessError) as exc:
                checks[mode] = str(exc) if type(exc) is ValueError else 'Pi preflight unavailable'
    print(json.dumps(checks, indent=2))
    return all(value.startswith('ready:') for value in checks.values())
