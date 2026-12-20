"""Local policy lookup for the native extension. No Pi launches, network or login reads."""
import json
import os
from pathlib import Path
import sqlite3
import sys

from access import check_breaker, state
import project
from profiles import PROFILES, RUNTIME, resolve, route


def check_models(models):
    path = state() / 'trials.sqlite'
    if path.exists():
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as db:
            for model in models:
                check_breaker(db, model)


def select(request):
    project.clean_workspace()
    root = Path.home() / '.pi/agent'
    for name in ('models.json', 'mcp.json', 'SYSTEM.md', 'APPEND_SYSTEM.md', 'AGENTS.override.md'):
        if os.path.lexists(root / name):
            raise ValueError('review unexpected Pi configuration: ' + name)
    for name in ('agents', 'extensions/subagent/config.json', 'extensions/pi-permission-system/config.json'):
        if (root / name).resolve(strict=True) != (Path(RUNTIME['project']) / name).resolve(strict=True):
            raise ValueError('wrong managed policy: ' + name)
    settings = json.loads((root / 'settings.json').read_text())
    if not (settings.get('retry', {}).get('enabled') is False and settings.get('cacheWarming') == 'off'
            and settings['retry'].get('provider', {}).get('maxRetries', 0) == 0
            and settings.get('subagents', {}).get('disableBuiltins') is True
            and settings.get('defaultProjectTrust') == 'never'):
        raise ValueError('review settings.json against native settings requirements')
    if any(key.startswith(('OPENAI_', 'PI_PERMISSION', 'PI_AUTH_', 'PI_API_')) or
           (key.startswith('PI_SUBAGENT') and not request.get('child')) for key in os.environ):
        raise ValueError('remove provider or policy environment overrides')
    profile = project.profile(request['role'] or route(request['text']))
    if request.get('child'):
        if profile['role'] not in project.profile('lead')['children']:
            raise ValueError('unknown pane worker')
        profile['tools'] = [name for name in profile['tools'] if name != 'bash'] + ['caller_ping', 'subagent_done']
    elif profile['role'] == 'orchestrator':
        profile['tools'] = [name for name in profile['tools'] if name not in ('subagents_enable', 'subagent_supervisor')]
        if request.get('panes'):
            profile['tools'].remove('bg_wait')
            profile['prompt'] = profile['prompt'].replace('agent, task and async', 'agent, name and task')
    if profile['role'] == 'frontend':
        profile['prompt'] += ' Read the offline modern web guide when relevant: ' + RUNTIME['extensions']['guidance']
    # A session choice never changes the role, its packages or any child's model.
    selection = request.get('selection', {})
    if request.get('child') and any(selection.get(k, profile[k]) != profile[k] for k in ('model', 'effort')):
        raise ValueError('worker selections are fixed')
    requested = selection.get('model', profile['model'])
    catalog = PROFILES['models']
    allowed = {key: value for key, value in catalog.items() if key in ('astra', 'sol', 'luna')}
    if request.get('fable') and not request.get('child'):
        allowed['fable'] = catalog['fable']
    model = allowed.get(requested, requested)
    ids = {v.split('/')[1]: v for v in allowed.values()}
    model = ids.get(model, model)
    if model not in allowed.values():
        raise ValueError('model not enabled for managed sessions')
    if model == catalog['fable'] and any(k.startswith(('ANTHROPIC_', 'CLAUDE_')) for k in os.environ):
        raise ValueError('remove Claude provider environment overrides')
    profile['model'] = model
    profile['effort'] = selection.get('effort', profile['effort'])
    profile['reserve'] = settings.get('compaction', {}).get('reserveTokens', 16384)
    profile['models'] = [model, *(resolve(role)['model'] for role in profile['children'])]
    check_models(profile['models'])
    return profile


if __name__ == '__main__':
    try:
        print(json.dumps(select(json.load(sys.stdin))))
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}))
