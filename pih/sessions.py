"""Resume the last *matching* Pi transcript without guessing a role from a follow-up."""
import hashlib
import json
import os
from pathlib import Path

from profiles import PROFILES, RUNTIME, resolve, team_profile


def root():
    key = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()
    return Path.home() / '.local/state/pi-harness/sessions' / key


def identity(profile, team):
    # No prompt, workspace name, user request, account details or trust decision on disk.
    result = {k: profile[k] for k in ('role', 'model', 'effort', 'packages')}
    result['team'] = team
    if profile.get('mode') == 'project':
        result['project'] = True
    if team or result.get('project'):
        # Managed sessions also bind the worker definitions and permission policy.
        profile = dict(profile, managed=RUNTIME['team' if team else 'project'])
    result['fingerprint'] = hashlib.sha256(json.dumps(profile, sort_keys=True).encode()).hexdigest()
    return result


def directory(profile, team):
    config = identity(profile, team)
    folder = root() / config['fingerprint']
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    metadata = folder / 'profile.json'
    if not metadata.exists():
        tmp = folder / f'.profile-{os.getpid()}'
        tmp.write_text(json.dumps(config))
        tmp.replace(metadata)
    if json.loads(metadata.read_text()) != config:
        raise ValueError('session identity mismatch')
    return folder


def resume(role, team, project_mode=False):
    if role != 'auto':
        role = PROFILES['aliases'].get(role, role)
        if role not in PROFILES['roles']:
            raise ValueError('resume expects a role or auto, not a new routing request')
    candidates = []
    for metadata in root().glob('*/profile.json'):
        if metadata.is_symlink() or metadata.parent.is_symlink():
            continue
        info = json.loads(metadata.read_text())
        if info.get('project', False) != project_mode or info['team'] != team or (role != 'auto' and info['role'] != role):
            continue
        for path in metadata.parent.glob('*.jsonl'):
            if not path.is_symlink() and path.is_file() and path.stat().st_size:
                candidates.append((path.stat().st_mtime_ns, path, info))
    if not candidates:
        raise ValueError('no matching harness session in this workspace; start a new one without --continue')
    _, path, info = max(candidates)
    if project_mode:
        import project
        profile = project.profile(info['role'])
    else:
        profile = team_profile() if team else resolve(info['role'], info['model'], info['packages'], info['effort'])
    if identity(profile, team) != info or path.parent.name != info['fingerprint']:
        raise ValueError('role definition changed; start a new session rather than changing a resumed role')
    return profile, path
