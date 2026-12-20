import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent))
import bench
import delegation
import evidence
import fable
import limits
import pair
import project
import sessions
import task
import visual
import viewport
from profiles import PROFILES, RUNTIME, command, resolve, route, subscription, team_profile, team_environment, variants


def cli():
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog='pih', description='Role launcher and benchmark planner. Preview by default.')
    parser.add_argument('entry', nargs='?', default='auto', help='auto, ROLE, project, doctor, map, observe, verify, inspect-ui, pair, check, compare ROLE, crosscheck, acknowledge, limits, summary, report or roles')
    parser.add_argument('request', nargs='*')
    parser.add_argument('--model', help='alias or provider/model')
    parser.add_argument('--effort', choices=['low', 'medium', 'high', 'xhigh'])
    parser.add_argument('--package', action='append', default=[])
    compare = parser.add_mutually_exclusive_group()
    compare.add_argument('--against', help='second model')
    compare.add_argument('--against-effort', choices=['low', 'medium', 'high', 'xhigh'])
    compare.add_argument('--remove-package', help='second profile omits an enabled package')
    compare.add_argument('--replace-package', metavar='OLD=NEW', help='swap one package in the second profile')
    compare.add_argument('--add-package', help='second profile has one additional package')
    suite = parser.add_mutually_exclusive_group()
    suite.add_argument('--task', choices=sorted(task.TASKS))
    suite.add_argument('--replay', type=Path, help='local Shopping reference directory for a blind User replay')
    parser.add_argument('--repeats', default=1, type=int)
    parser.add_argument('--execute', type=int, metavar='REQUESTS', help='live trial limit, 1–4; UI reviews permit one episode of up to eight turns')
    parser.add_argument('--site', type=Path, help='observe, verify or inspect-ui: owner-staged public static snapshot')
    parser.add_argument('--frames', type=Path, help='optional new private screenshot directory outside the site')
    parser.add_argument('--claude-route', choices=['stock', 'bridge'], help='one explicit Fable calibration')
    parser.add_argument('--requalify-timeout', metavar='ID', help='explicit new bridge Tester protocol after a reviewed legacy timeout')
    parser.add_argument('--confirm-no-overage', action='store_true', help='confirm paid credits/overage are disabled and included use is authorized')
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--team', action='store_true', help='opt-in read-only planning team (lead only)')
    modes.add_argument('--project', action='store_true', help='managed trusted work profile, with approvals and role defaults')
    parser.add_argument('--trusted', action='store_true', help='launch interactive Pi with host permissions')
    parser.add_argument('--continue', action='store_true', dest='resume', help='resume newest matching role and launch profile here')
    args = parser.parse_args()
    if args.requalify_timeout is not None and (not args.requalify_timeout or args.entry != 'compare'
            or args.claude_route != 'bridge' or args.task != task.TESTER):
        parser.error('requalification requires a prior claim ID and the bridge Tester calibration')
    changes = dict(model=args.against, effort=args.against_effort, add=args.add_package,
                   remove=args.remove_package, replace=args.replace_package)
    if args.entry in PROFILES['observers']:
        if (args.model or args.package or args.effort or args.team or args.resume or args.repeats != 1
                or args.trusted or args.task or args.replay or args.claude_route or args.confirm_no_overage
                or any(c is not None for c in changes.values())):
            parser.error('UI jobs only take a goal, --site, optional --project, --frames and --execute 1')
        viewport.launch(args)
        return
    if args.site or args.frames:
        parser.error('use observe, verify or inspect-ui for an isolated UI review')
    if args.confirm_no_overage and (not args.claude_route or args.execute != 1):
        parser.error('confirmation applies to one explicit Claude calibration only')
    if args.entry != 'compare' and (args.execute is not None or args.task or args.replay or args.claude_route or args.repeats != 1
                                    or any(c is not None for c in changes.values())):
        parser.error('trial and comparison options require compare ROLE')
    if args.entry in ('map', 'doctor'):
        if args.request or args.team or args.project or args.resume or args.trusted or args.model or args.package or args.effort:
            parser.error('map and doctor take no launch options')
        if args.entry == 'map':
            project.mapping()
        elif not project.doctor():
            sys.exit(1)
        return
    if args.entry == 'project':
        args.project = True
        args.entry = 'lead'
    if args.project and (args.team or args.model or args.package or args.effort or args.entry in (
            'compare', 'check', 'limits', 'report', 'summary', 'roles', 'acknowledge', 'crosscheck', 'pair')):
        parser.error('managed project launches require a role or routing request and no overrides')
    if args.entry == 'compare' and (args.team or args.trusted or args.resume):
        parser.error('comparison does not launch or resume a trusted interactive session')
    if not 1 <= args.repeats <= 20:
        parser.error('choose 1–20 repetitions')
    if args.entry == 'limits':
        limits.report(args.request)
        return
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
    if args.entry in ('report', 'summary'):
        with closing(bench.ledger()) as db:
            print(json.dumps(bench.report(db) if args.entry == 'report' else bench.summary(db), indent=2))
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
        if args.request == ['browser']:
            import preview_check
            print(preview_check.check())
            return
        if args.request and args.request != ['evidence']:
            parser.error('check accepts browser, evidence or no arguments')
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
        profiles = variants(resolve(role, args.model, args.package, args.effort), **changes)
        names = [name for name in task.TASKS if task.role(name) == profiles[0]['role']
                 and (args.task is not None or (name not in task.REVIEWS and name not in task.MANAGER))]
        if args.task is not None:
            if args.task not in names:
                parser.error('task requires ' + task.role(args.task))
            names = [args.task]
        if args.claude_route:
            if (args.task not in fable.TASKS or len(profiles) != 1 or args.package or args.repeats != 1
                    or profiles[0]['model'] != 'claude-bridge/' + fable.MODEL or profiles[0]['effort'] != 'high'):
                parser.error('Claude calibration requires one Manager document or changelog task, --model fable, high, no interventions')
            if args.execute is None:
                print(json.dumps(dict(adapter=args.claude_route, model=fable.MODEL, task=args.task, tools=[],
                                      planned_trials=1, deadlines_seconds=fable.DEADLINES, requalifies=args.requalify_timeout,
                                      requires='first-party Max/Ultra login and explicit no-overage confirmation')))
                return
            if args.execute != 1 or not args.confirm_no_overage:
                parser.error('requires --execute 1 and --confirm-no-overage; no automated billing cap')
            with bench.exclusive(), closing(bench.ledger()) as db:
                fable.calibration(db, profiles[0], args.task, args.claude_route, args.requalify_timeout)
            return
        adapter = 'SWE-Lancer proposal selection, no repository or tools' if args.task in task.MANAGER else 'one-shot, no tools'
        replay = None
        if args.replay:
            if profiles[0]['role'] != 'user' or any(p['packages'] for p in profiles):
                parser.error('replay requires the User role without packages')
            replay = visual.read(args.replay)
            names = list(replay)
            adapter = 'Shopping outcome replay, three screenshots, no navigation or tools'
        if args.task in task.REVIEWS:
            if any(p['packages'] for p in profiles):
                parser.error('MCP evidence checks do not allow package overrides')
            adapter = 'MCP evidence, two turns, one read'
            profiles = [dict(p, tools=evidence.NAMES) for p in profiles]
        supported = bool(names) and all(PROFILES['packages'][k]['kind'] == 'prompt'
                                        for p in profiles for k in p['packages'])
        if args.execute is None:
            print(json.dumps(dict(profiles=profiles, tasks=names, repeats=args.repeats,
                                  adapter=adapter if supported else None,
                                  planned_trials=len(names) * len(profiles) * args.repeats if supported else 0,
                                  blocked_models=bench.blocked_models(profiles)), indent=2))
            return
        if not supported:
            parser.error('no qualified live adapter for this role/package combination')
        trials = (trial for i, name in enumerate(names)
                  for trial in bench.plan(profiles if i % 2 == 0 else profiles[::-1], args.repeats, name,
                                          replay[name] if replay else None))
        bench.run_trials(trials, args.execute, replay)
        return
    role = args.entry
    request = ' '.join(args.request)
    if role not in PROFILES['roles'] and role not in PROFILES['aliases'] and role != 'auto':
        request, role = (role + ' ' + request).strip(), 'auto'
    if args.resume:
        if args.model or args.package or args.effort:
            parser.error('resume restores the previous profile; overrides require a new session')
        profile, transcript = sessions.resume(role, args.team, project_mode=args.project)
    else:
        if role == 'auto':
            if not request and sys.stdin.isatty():
                request = input('What would you like to do? ').strip()
            role = route(request)
        profile = project.profile(role) if args.project else resolve(role, args.model, args.package, args.effort)
        if args.team:
            if profile['role'] != 'orchestrator' or args.model or args.package or args.effort:
                parser.error('--team requires lead with no overrides')
            profile = team_profile()
    if not args.trusted:
        print(json.dumps(profile, indent=2))
        return
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('interactive terminal required')
    if profile['role'] == 'user' or (not (args.team or args.project) and any(
            PROFILES['packages'][k]['kind'] == 'delegation' for k in profile['packages'])):
        parser.error('User is isolated; delegation requires a managed planning or project lead')
    if request.startswith('@'):
        parser.error('attachment expansion not supported by launcher')
    env = project.interactive_env()
    if args.project:
        env = project.environment(env)
    if args.team:
        project.clean_workspace()
        env = team_environment(env)
    if 'guidance' in profile['packages']:
        env['PATH'] = RUNTIME['guidanceBin'] + os.pathsep + env['PATH']
    with closing(bench.ledger()) as db:
        bench.check_breaker(db, profile['model'])
        if 'nicobailon' in profile['packages']:
            for child in profile['children']:
                bench.check_breaker(db, resolve(child)['model'])
    subscription(profile, Path.cwd(), env)
    cmd = command(profile) + ['--session-dir', str(sessions.directory(profile, args.team))]
    # Only the interactive owner process receives the multiplexer integration.
    if env.get('HERDR_ENV') == '1' and env.get('HERDR_PANE_ID') and env.get('HERDR_SOCKET_PATH'):
        cmd += ['-e', RUNTIME['herdr']]
    if args.resume:
        cmd += ['--session', str(transcript)]
    if request:
        cmd += ['--', request]
    print(f"{profile['role']} · {profile['model']} · {profile['effort']} · trusted host", flush=True)
    os.execve(cmd[0], cmd, env)


if __name__ == '__main__':
    try:
        cli()
    except subprocess.TimeoutExpired as exc:
        sys.exit(f'pih: subprocess timed out after {exc.timeout}s; review any open claim before continuing')
    except subprocess.SubprocessError:
        sys.exit('pih: subprocess failed; command and output withheld')
    except (ValueError, RuntimeError, OSError, EOFError) as exc:
        sys.exit(f'pih: {exc}')
