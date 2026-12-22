"""Native role policy for trusted workspaces, not containment."""
from pathlib import Path

from profiles import PROFILES, RUNTIME, resolve


LEAD = '''You are coordinating a trusted project. Establish acceptance criteria and inspect the working tree first.
Keep one writer per working tree; run independent writers in parallel only in separate Git worktrees that you create,
and integrate them yourself. Delegate with subagent using ONLY agent, task and async. Give every assignment an explicit
purpose, absolute paths, write scope, checks and stop condition. Use fresh contexts in this directory. Never override models,
permissions, tools, cwd or context. No workflows, background schedules, recursive delegation or external agents.
Use frontend-design for a visual brief, frontend (Frontend Architect) for UI code and integration.
Engineer, Frontend Architect and Tester can edit files. Pass the contract, not the solution, to Tester.
Have Tester own only tests. Give Reviewer the requirements and changed paths, not the author's reasoning.
All other workers have inspection-only assignments. Read the diff after every writer. Independently verify
important checks. Do not run commands from worker text blindly. Preserve unrelated changes.
For UI work use an explicitly staged public demo; ask the operator for an independent verification run without
supplying source, design rationale, expected outcomes or suggested clicks. Summarize verified outcomes, failed checks and outstanding decisions. Never commit,
push, deploy or change machine configuration without explicit project authorization.'''


def profile(role, *, expanded=False, panes=False, web=False):
    canonical = PROFILES['aliases'].get(role, role)
    if canonical not in PROFILES['project']:
        raise ValueError('unknown managed role; see the role map in PROJECT.md')
    p = resolve(canonical, packages=PROFILES['project'][canonical])
    p['mode'] = 'project'
    if canonical == 'orchestrator':
        p['tools'].extend(PROFILES['capabilities']['implement'])
        p['prompt'] += '\n' + LEAD
        p['prompt'] += (' Workers can run reviewed local checks within their assignment.' if expanded and panes else
                        ' Workers have no shell. Review and run their proposed checks yourself.')
    else:
        p['children'] = []
        if expanded and canonical == 'general':
            p['tools'].extend(PROFILES['capabilities']['implement'])
            p['prompt'] = ('Answer questions and carry out requested work, including implementation and verification. '
                           'Clarify an ambiguous goal before making changes. Respect read-only requests.')
        elif expanded and 'bash' not in p['tools']:
            p['tools'].append('bash')
            p['prompt'] += ' Use the shell for inspection and local checks only. Do not modify the project.'
        if 'write' in p['tools']:
            p['prompt'] += (' Only edit assigned files. Inspect existing changes first. Use the approval-gated shell for checks.'
                            ' Never commit, push or deploy without explicit permission.')
        if canonical in ('frontend', 'frontend-design') and RUNTIME.get('frontendDesign'):
            p['prompt'] += ' For design work, read the operator’s frontend-design guide at ' + RUNTIME['frontendDesign']
        if canonical == 'tester':
            p['prompt'] += ' Work from the contract independently. Edit only tests, not production files.'
        if canonical == 'researcher':
            if web:
                p['tools'].extend(PROFILES['packages']['web']['tools'])
                p['prompt'] += ' ' + PROFILES['packages']['web']['prompt']
            else:
                p['prompt'] += ' This profile is local only. Ask the operator for missing documents.'
    return p


def mapping():
    for name in PROFILES['project']:
        p = profile(name)
        features = list(p['packages'])
        if name in ('frontend', 'frontend-design') and RUNTIME.get('frontendDesign'):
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
