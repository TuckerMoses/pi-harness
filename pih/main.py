import argparse
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent))
import bench
import delegation
import evidence
import pair
import task
from profiles import PROFILES, RUNTIME, command, resolve, route, subscription, team_profile, team_environment


def cli():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog='pih', description='Role launcher and benchmark planner. Preview by default.')
    parser.add_argument('entry', nargs='?', default='auto', help='auto, ROLE, check, compare ROLE, report or roles')
    parser.add_argument('request', nargs='*')
    parser.add_argument('--model', help='alias or provider/model')
    parser.add_argument('--effort', choices=['low', 'medium', 'high', 'xhigh'])
    parser.add_argument('--package', action='append', default=[])
    compare = parser.add_mutually_exclusive_group()
    compare.add_argument('--against', help='second model')
    compare.add_argument('--add-package', help='second profile has one additional package')
    parser.add_argument('--task', choices=sorted(task.TASKS))
    parser.add_argument('--repeats', default=1, type=int)
    parser.add_argument('--execute', type=int, metavar='REQUESTS', help='explicit live one-shot batch, 1–4')
    parser.add_argument('--team', action='store_true', help='opt-in read-only planning team (lead only)')
    parser.add_argument('--trusted', action='store_true', help='launch interactive Pi with host permissions')
    parser.add_argument('--continue', action='store_true', dest='resume', help='resume last explicit role here')
    args = parser.parse_args()
    if args.execute is not None and args.entry != 'compare':
        parser.error('--execute is for compare only')
    if args.entry == 'crosscheck':
        if not 2 <= len(args.request) <= 9:
            parser.error('crosscheck TESTER_ID ENGINEER_ID [up to seven more Engineer IDs]')
        with closing(bench.ledger()) as db:
            print(json.dumps(bench.crosscheck(db, args.request[0], args.request[1:]), indent=2))
        return
    if args.entry == 'acknowledge':
        if len(args.request) != 1:
            parser.error('acknowledge requires a reviewed trial ID')
        with bench.exclusive(), closing(bench.ledger()) as db:
            bench.acknowledge(db, args.request[0])
        print('marked reviewed; not retried')
        return
    if args.entry == 'report':
        with closing(bench.ledger()) as db:
            print(json.dumps(bench.report(db), indent=2))
        return
    if args.entry == 'pair':
        if any((args.team, args.resume, args.package, args.model, args.against, args.add_package,
                args.task, args.effort, args.repeats != 1)):
            parser.error('pair is a fixed three-turn Frontend / Engineer discussion; no overrides')
        profiles = pair.participants()
        if not args.trusted:
            print(json.dumps(dict(roles=profiles, steps=pair.STEPS, tools=[]), indent=2))
            return
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            parser.error('pair requires per-turn approval from an interactive terminal')
        pair.interactive(' '.join(args.request), profiles)
        return
    if args.entry == 'roles':
        for name in PROFILES['roles']:
            p = resolve(name)
            print(f"{name:15} {p['model']:35} {p['effort']}")
        return
    if args.entry == 'check':
        print(evidence.check(), flush=True)
        if args.request == ['evidence']:
            return
        for name in sorted(task.TASKS):
            print(task.controls(name), flush=True)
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
        names = [name for name in task.TASKS if task.role(name) == profiles[0]['role']]
        if args.task is not None:
            if args.task not in names:
                parser.error('task requires ' + task.role(args.task))
            names = [args.task]
        if args.execute is None:
            print(json.dumps(dict(profiles=profiles, tasks=names, repeats=args.repeats,
                                  adapter='one-shot, no tools'), indent=2))
            return
        if not names or any(PROFILES['packages'][k]['kind'] != 'prompt' for p in profiles for k in p['packages']):
            parser.error('no qualified live adapter for this role/package combination')
        trials = (trial for i, name in enumerate(names)
                  for trial in bench.plan(profiles if i % 2 == 0 else profiles[::-1], args.repeats, name))
        bench.run_trials(trials, args.execute)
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
    if args.team:
        if profile['role'] != 'orchestrator' or args.model or args.package or args.effort:
            parser.error('--team requires lead with no overrides')
        profile = team_profile()
    if not args.trusted:
        print(json.dumps(profile, indent=2))
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('interactive terminal required')
    if profile['role'] == 'user' or any(PROFILES['packages'][k]['kind'] == 'delegation' for k in args.package):
        parser.error('User unavailable; delegation is restricted to the managed --team lead profile')
    if request.startswith('@'):
        parser.error('attachment expansion not supported by launcher')
    env = {k: v for k, v in os.environ.items() if not k.startswith(('OPENAI_', 'ANTHROPIC_', 'PI_CODING_AGENT_'))}
    if args.team:
        # Third-party discovery isn't identical to core Pi project trust. Don't
        # blend local agent definitions or overrides with the generated set.
        for directory in (Path.cwd(), *Path.cwd().parents):
            if any((directory / path).exists() for path in ('.pi/agents', '.pi/settings.json', '.agents/agents')):
                parser.error('team requires a clean checkout without local agent definitions or Pi settings')
        env = team_environment(env)
    if 'guidance' in profile['packages']:
        env['PATH'] = RUNTIME['guidanceBin'] + os.pathsep + env['PATH']
    subscription(profile, Path.cwd(), env)
    key = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()
    session_role = 'team' if args.team else profile['role']
    sessions = Path.home() / '.local/state/pi-harness/sessions' / session_role / key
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
    except (ValueError, RuntimeError, OSError, EOFError, subprocess.SubprocessError) as exc:
        sys.exit(f'pih: {exc}')
