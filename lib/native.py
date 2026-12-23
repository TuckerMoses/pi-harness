"""Local policy lookup for the native extension. No Pi launches, network or login reads."""
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import NamedTemporaryFile

from access import check_breaker, read_regular, state
import project
from profiles import PROFILES, RUNTIME, route


CATALOG = PROFILES['models']
WORKERS = PROFILES['roles']['orchestrator']['children']
EFFORTS = ('low', 'medium', 'high', 'xhigh')


def model_id(value, bridge):
    allowed = [v for v in CATALOG.values() if bridge or v.startswith('openai/')]
    value = CATALOG.get(value, value)
    for full in allowed:
        if value in (full, full.split('/')[1]):
            return full
    raise ValueError('model not enabled for managed sessions')


def read_overrides():
    path = Path.home() / '.pi/agent/role-models.json'
    overrides = {}
    if os.path.lexists(path):
        meta = path.lstat()
        if meta.st_uid != os.getuid() or meta.st_nlink != 1 or meta.st_mode & 0o077:
            raise ValueError('expected a private role-models.json')
        overrides = json.loads(read_regular(path, 16384))
        if not isinstance(overrides, dict):
            raise ValueError('invalid role defaults')
    return overrides


def role_default(name, selection, bridge, panes):
    if not isinstance(selection, dict) or set(selection) != {'model', 'effort'}:
        raise ValueError('invalid role defaults')
    if not isinstance(selection['model'], str) or selection['effort'] not in EFFORTS:
        raise ValueError('expected a model and low, medium, high or xhigh')
    model = model_id(selection['model'], bridge and name != 'user')
    spec = PROFILES['roles'][name]
    if not panes and name in WORKERS and (model != CATALOG[spec['model']] or selection['effort'] != spec['effort']):
        raise ValueError('permanent worker changes require Herdr; use /model for this portable session')
    return dict(selection, model=model)


def defaults(bridge, panes, change=None, expected=None):
    """One snapshot for routing, newly launched panes and the qualification runner."""
    preset = RUNTIME.get('modelPreset', 'openai')
    base = PROFILES['claudeDefaults'] if preset == 'claude' else {}
    if base and not (bridge and panes):
        raise ValueError('Claude defaults require the managed bridge and Herdr workers')
    roles = {name: dict(model=CATALOG[base.get(name, spec['model'])], effort=spec['effort'])
             for name, spec in PROFILES['roles'].items()}
    overrides = read_overrides()
    revision = hashlib.sha256(json.dumps([preset, overrides], sort_keys=True).encode()).hexdigest()
    if expected is not None and expected != revision:
        raise ValueError('role defaults changed; review and try again')
    target = None
    if change is not None:
        name = change['role']
        target = PROFILES['aliases'].get(name, name)
        if target not in roles:
            raise ValueError('unknown role')
    invalid = []
    for name, selection in sorted(overrides.items()):
        if name not in roles:
            raise ValueError('unknown role in role-models.json; review the file manually')
        try:
            resolved = role_default(name, selection, bridge, panes)
        except ValueError:
            invalid.append(name)
        else:
            if name != target:
                roles[name] = resolved
    if invalid:
        # Never return a partly valid routing table. Only a confirmed reset of
        # one invalid entry may proceed; leave every other override untouched.
        if target not in invalid or not change.get('reset'):
            raise ValueError('Incompatible override. Run /role model reset ' + invalid[0])
        del overrides[target]
        invalid.remove(target)
        return dict(repair=True, target=target, remaining=invalid, overrides=overrides, revision=revision)
    if target:
        if change.get('reset'):
            overrides.pop(target, None)
        else:
            roles[target] = overrides[target] = role_default(target, dict(model=change['model'], effort=change['effort']),
                                                           bridge, panes)
    return dict(roles=roles, target=target, overrides=overrides, revision=revision, preset=preset)


def persist(request):
    directory = Path.home() / '.pi/agent'
    # Pi can atomically replace settings.json; lock a stable inode instead.
    lock = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = defaults(request['fable'], request['panes'], request['change'], request['expected'])
        with NamedTemporaryFile(dir=directory, delete=False) as out:
            try:
                out.write((json.dumps(data['overrides'], sort_keys=True, indent=2) + '\n').encode())
                out.flush()
                os.fsync(out.fileno())
                os.replace(out.name, directory / 'role-models.json')
            finally:
                Path(out.name).unlink(missing_ok=True)
    finally:
        os.close(lock)
    return {'saved': True}


def check_models(models):
    path = state() / 'trials.sqlite'
    if path.exists():
        with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
            for model in models:
                check_breaker(db, model)
                if model.startswith('claude-bridge/'):
                    check_breaker(db, model.replace('claude-bridge/', 'claude-code/'))


def checked_settings(root):
    """Pi's settings, or an error with one command that repairs them."""
    try:
        settings = json.loads((root / 'settings.json').read_text())
        retry, compaction = settings.get('retry', {}), settings.get('compaction', {})
        limits = [compaction, *compaction.get('modelOverrides', {}).values()]
        wrong = [need for need, ok in {
            'retry.enabled false': retry.get('enabled') is False,
            'retry.provider.maxRetries 0': retry.get('provider', {}).get('maxRetries', 0) == 0,
            'cacheWarming "off"': settings.get('cacheWarming') == 'off',
            'subagents.disableBuiltins true': settings.get('subagents', {}).get('disableBuiltins') is True,
            'defaultProjectTrust "never"': settings.get('defaultProjectTrust') == 'never',
            'whole numbers for reserveTokens': all(type(x.get('reserveTokens', 0)) is int for x in limits),
        }.items() if not ok]
        if not wrong:
            return settings
        problem = 'needs ' + ', '.join(wrong)
    except (OSError, ValueError, TypeError, AttributeError):
        problem = 'is missing or invalid'
    raise ValueError(f"settings.json {problem}. Correct it, or run `install -b -m 600 {RUNTIME['project']}/settings.json "
                     '~/.pi/agent/settings.json` (keeps your file as settings.json~). Then /reload')


def check_overrides():
    try:
        unknown = set(read_overrides()) - set(PROFILES['roles'])
        if unknown:
            raise ValueError('unknown role ' + min(unknown))
    except (OSError, ValueError) as error:
        raise ValueError(f'Unusable role defaults ({error}). Run `mv -b ~/.pi/agent/role-models.json '
                         '~/.pi/agent/role-models.json.bad` to use the configured ones. Then /reload') from None


def select(request):
    project.clean_workspace()
    root = Path.home() / '.pi/agent'
    for name in ('models.json', 'mcp.json', 'SYSTEM.md', 'APPEND_SYSTEM.md', 'AGENTS.override.md'):
        if os.path.lexists(root / name):
            raise ValueError('review unexpected Pi configuration: ' + name)
    for name in ('agents', 'extensions/subagent/config.json', 'extensions/pi-permission-system/config.json'):
        try:
            managed = (root / name).resolve(strict=True) == (Path(RUNTIME['project']) / name).resolve(strict=True)
        except OSError:
            managed = False
        # Activating a configuration moves these links under a running session.
        if not managed:
            raise ValueError(f'{name} is not the managed policy this session loaded. After activating a configuration, '
                             'run /reload. If this repeats, activate the configuration again')
    settings = checked_settings(root)
    extra = sorted(key for key in os.environ if key.startswith(('OPENAI_', 'PI_PERMISSION', 'PI_AUTH_', 'PI_API_')) or
                   (key.startswith('PI_SUBAGENT') and not request.get('child')))
    if extra:
        raise ValueError('remove provider or policy environment overrides. Exit Pi and run `unset ' + ' '.join(extra) + '`')
    check_overrides()
    if request.get('operation') and request.get('child'):
        raise ValueError('worker selections are fixed')
    if request.get('operation') == 'save':
        return persist(request)
    if request.get('operation') == 'defaults':
        return defaults(request.get('fable'), request.get('panes'), request.get('change'))
    data = defaults(request.get('fable'), request.get('panes'))
    expanded = request.get('expanded') is True
    profile = project.profile(request['role'] or route(request['text']), expanded=expanded, panes=request.get('panes'),
                              web=request.get('web') is True)
    if request.get('child'):
        if profile['role'] not in project.profile('lead')['children']:
            raise ValueError('unknown pane worker')
        if not expanded or not request.get('panes'):
            profile['tools'] = [name for name in profile['tools'] if name != 'bash']
        profile['tools'] += ['caller_ping', 'subagent_done']
    elif profile['role'] == 'orchestrator':
        profile['tools'] = [name for name in profile['tools'] if name not in ('subagents_enable', 'subagent_supervisor')]
        if request.get('panes'):
            profile['tools'].remove('bg_wait')
            profile['prompt'] = profile['prompt'].replace(
                'agent, task and async', 'agent, name and task, plus optional model, thinking and accept').replace(
                'Never override models,\npermissions,', 'Never override\npermissions,')
            names = [k for k, v in CATALOG.items() if request.get('fable') or v.startswith('openai/')]
            profile['prompt'] += (' Workers start on their role defaults. When an assignment clearly needs more or less, '
                                  f"set model ({', '.join(names)}) and thinking ({', '.join(EFFORTS)}) for that launch.")
            profile['tools'] += PROFILES['workerControls']
            profile['prompt'] += (' subagents_list shows your workers, and subagent_interrupt pauses one. To continue a paused '
                                  'worker, or one that ended or lost its process, call subagent with resume set to its ID, '
                                  'after subagent_cancel if it is still running, paused or idle.')
            profile['prompt'] += (' When a worker changes code and the subagent tool offers accept, pass the test command there. Only '
                                  '"Check: accepted" shows that it passed, never the report. Do not count a regression test for a bug fix '
                                  'without output that shows it failing on the old code. When a result lists changed test files, read '
                                  'that diff first. Use the separate Tester only for risky, clearly specified work, not for small edits.')
    if profile['role'] in ('frontend', 'frontend-design'):
        profile['prompt'] += ' Read the offline modern web guide when relevant: ' + RUNTIME['extensions']['guidance']
    # A session choice never changes the role, its packages or any role's default. The
    # orchestrator's choice for one worker arrives as that worker's launch selection.
    selection = request.get('selection', {})
    profile.update(data['roles'][profile['role']])
    if request.get('child') and not request.get('restoring') and selection and (
            selection.get('model') not in CATALOG.values() or selection.get('effort') not in EFFORTS):
        raise ValueError('invalid worker selection')
    model = model_id(selection.get('model', profile['model']), request.get('fable'))
    # The bridge's SDK sets its own version in Pi's process on the first Claude request.
    extra = sorted(k for k in os.environ if k.startswith(('ANTHROPIC_', 'CLAUDE_')) and k != 'CLAUDE_AGENT_SDK_VERSION')
    if model.startswith('claude-bridge/') and extra:
        raise ValueError('remove Claude provider environment overrides. Exit Pi and run `unset ' + ' '.join(extra) + '`')
    profile['model'] = model
    profile['effort'] = selection.get('effort', profile['effort'])
    compaction = settings.get('compaction', {})
    override = compaction.get('modelOverrides', {}).get(model, {})
    profile['reserve'] = override.get('reserveTokens', compaction.get('reserveTokens', 16384))
    # Only what this session itself uses. The extension checks a worker's model when Lead starts it.
    profile['models'] = [model]
    if expanded and request.get('child') and CATALOG['luna'] not in profile['models']:
        profile['models'].append(CATALOG['luna'])
    check_models(profile['models'])
    return profile


if __name__ == '__main__':
    try:
        print(json.dumps(select(json.load(sys.stdin))))
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, sqlite3.Error) as error:
        print(json.dumps({'error': str(error)}))
