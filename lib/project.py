"""Native role policy for trusted workspaces, not containment."""
from pathlib import Path

from profiles import PROFILES, RUNTIME, resolve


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
        raise ValueError('unknown managed role; see the role map in PROJECT.md')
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
