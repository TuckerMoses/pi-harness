import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent))
import bench
import delegation
import task
from profiles import PROFILES, command, resolve, route, subscription


def cli():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog='pih', description='Role launcher and benchmark planner. Preview by default.')
    parser.add_argument('entry', nargs='?', default='auto', help='auto, ROLE, check, compare ROLE or roles')
    parser.add_argument('request', nargs='*')
    parser.add_argument('--model', help='alias or provider/model')
    parser.add_argument('--effort', choices=['low', 'medium', 'high', 'xhigh'])
    parser.add_argument('--package', action='append', default=[])
    compare = parser.add_mutually_exclusive_group()
    compare.add_argument('--against', help='second model')
    compare.add_argument('--add-package', help='second profile has one additional package')
    parser.add_argument('--repeats', default=1, type=int)
    parser.add_argument('--execute', type=int, metavar='REQUESTS', help='explicit live one-shot batch, 1–4')
    parser.add_argument('--trusted', action='store_true', help='launch interactive Pi with host permissions')
    parser.add_argument('--continue', action='store_true', dest='resume', help='resume last explicit role here')
    args = parser.parse_args()
    if args.execute is not None and args.entry != 'compare':
        parser.error('--execute is for compare only')
    if args.entry == 'roles':
        for name in PROFILES['roles']:
            p = resolve(name)
            print(f"{name:15} {p['model']:35} {p['effort']}")
        return
    if args.entry == 'check':
        print(task.controls(), flush=True)
        for key in ['nicobailon', 'tintinweb']:
            for nested in (False, True):
                print(delegation.run(key, nested), flush=True)
        return
    if args.entry == 'compare':
        if len(args.request) != 1:
            parser.error('compare requires one role')
        role = args.request[0]
        profiles = [resolve(role, args.model, args.package, args.effort)]
        if args.against or args.add_package:
            packages = args.package + ([args.add_package] if args.add_package else [])
            profiles.append(resolve(role, args.against or args.model, packages, args.effort))
        if args.execute is None:
            print(json.dumps(profiles, indent=2))
            return
        if any(p['role'] != 'engineer' or any(PROFILES['packages'][k]['kind'] != 'prompt'
               for k in p['packages']) for p in profiles):
            parser.error('live adapter currently supports only Engineer, without tools, with optional prompt packages')
        bench.run_trials(bench.plan(profiles, args.repeats), args.execute)
        return
    if args.against or args.add_package:
        parser.error('use compare ROLE to plan a pair')
    role = args.entry
    request = ' '.join(args.request)
    if role not in PROFILES['roles'] and role not in PROFILES['aliases'] and role != 'auto':
        request, role = (role + ' ' + request).strip(), 'auto'
    if role == 'auto':
        if args.resume:
            parser.error('resume requires the original role')
        if not request and sys.stdin.isatty():
            request = input('What would you like to do? ').strip()
        role = route(request)
    profile = resolve(role, args.model, args.package, args.effort)
    if not args.trusted:
        print(json.dumps(profile, indent=2))
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('interactive terminal required')
    if profile['role'] == 'user' or any(PROFILES['packages'][k]['kind'] == 'delegation' for k in args.package):
        parser.error('isolated browser and live delegation are not qualified yet')
    if request.startswith('@'):
        parser.error('attachment expansion not supported by launcher')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('OPENAI_', 'ANTHROPIC_', 'PI_CODING_AGENT_'))}
    subscription(profile, Path.cwd(), env)
    key = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()
    sessions = Path.home() / '.local/state/pi-harness/sessions' / profile['role'] / key
    sessions.mkdir(parents=True, exist_ok=True)
    cmd = command(profile) + ['--session-dir', str(sessions)]
    if args.resume:
        cmd += ['--continue']
    if request:
        cmd += ['--', request]
    print(f"{profile['role']} · {profile['model']} · {profile['effort']} · trusted host", flush=True)
    os.execve(cmd[0], cmd, env)


if __name__ == '__main__':
    try:
        cli()
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f'pih: {exc}')
