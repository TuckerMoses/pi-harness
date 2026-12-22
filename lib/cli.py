"""Explicit benchmark and evaluation commands. Interactive sessions belong to Pi."""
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
import task
import visual
import viewport
from profiles import PROFILES, resolve, variants


def parser():
    root = argparse.ArgumentParser(prog='pi-bench', description='Evaluate Pi profiles. Trials preview by default.')
    commands = root.add_subparsers(dest='entry', required=True)
    for name in ('map', 'roles', 'report', 'summary'):
        commands.add_parser(name)
    for name in ('limits', 'check'):
        commands.add_parser(name).add_argument('request', nargs='*')
    suite = commands.add_parser('role-suite', help='preview the fixed /role benchmark suite')
    suite.add_argument('--again', action='store_true')
    suite.add_argument('--execute', metavar='PLAN_DIGEST')
    suite.add_argument('--confirm-no-overage', action='store_true')
    suite.add_argument('--results', action='store_true')
    commands.add_parser('acknowledge').add_argument('trial')
    cross = commands.add_parser('crosscheck')
    cross.add_argument('tester')
    cross.add_argument('engineers', nargs='+')
    for name in PROFILES['observers']:
        ui = commands.add_parser(name)
        ui.add_argument('request', nargs='+', metavar='GOAL')
        ui.add_argument('--site', type=Path, required=True, help='owner-staged public static snapshot')
        ui.add_argument('--frames', type=Path, help='new private screenshot directory outside the site')
        ui.add_argument('--execute', type=int, choices=[1], help='one episode of up to eight turns')
    peer = commands.add_parser('pair', help='fixed tool-free Frontend / Engineer exchange')
    peer.add_argument('request', nargs='+', metavar='BRIEF')
    peer.add_argument('--execute', type=int, choices=[3], help='three individually approved requests')
    trial = commands.add_parser('compare')
    trial.add_argument('role')
    trial.add_argument('--model', help='alias or provider/model')
    levels = ['low', 'medium', 'high', 'xhigh']
    trial.add_argument('--effort', choices=levels)
    trial.add_argument('--package', action='append', default=[])
    axis = trial.add_mutually_exclusive_group()
    axis.add_argument('--against', help='second model')
    axis.add_argument('--against-effort', choices=levels)
    axis.add_argument('--remove-package')
    axis.add_argument('--replace-package', metavar='OLD=NEW')
    axis.add_argument('--add-package')
    suite = trial.add_mutually_exclusive_group()
    suite.add_argument('--task', choices=sorted(task.TASKS))
    suite.add_argument('--replay', type=Path, help='local Shopping reference directory for a blind User replay')
    trial.add_argument('--repeats', default=1, type=int, choices=range(1, 21))
    trial.add_argument('--execute', type=int, choices=range(1, 5), help='live trial limit')
    trial.add_argument('--claude-route', choices=['stock', 'bridge'], help='one explicit Fable calibration')
    trial.add_argument('--requalify-timeout', metavar='ID', help='new bridge Tester protocol after a reviewed legacy timeout')
    trial.add_argument('--confirm-no-overage', action='store_true', help='confirm paid credits/overage disabled and included use authorized')
    return root


def compare(args):
    if args.requalify_timeout is not None and (not args.requalify_timeout or args.claude_route != 'bridge' or args.task != task.TESTER):
        raise ValueError('requalification requires a prior claim ID and the bridge Tester calibration')
    if args.confirm_no_overage and (not args.claude_route or args.execute != 1):
        raise ValueError('confirmation applies to one explicit Claude calibration only')
    profiles = variants(resolve(args.role, args.model, args.package, args.effort), model=args.against,
                        effort=args.against_effort, add=args.add_package,
                        remove=args.remove_package, replace=args.replace_package)
    names = [name for name in task.TASKS if task.role(name) == profiles[0]['role']
             and (args.task is not None or (name not in task.REVIEWS and name not in task.MANAGER))]
    if args.task is not None:
        if args.task not in names:
            raise ValueError('task requires ' + task.role(args.task))
        names = [args.task]
    if args.claude_route:
        if (args.task not in fable.TASKS or len(profiles) != 1 or args.package or args.repeats != 1
                or profiles[0]['model'] != 'claude-bridge/' + fable.MODEL or profiles[0]['effort'] != 'high'):
            raise ValueError('Claude calibration requires one Manager document or changelog task, --model fable, high, no interventions')
        if args.execute is None:
            print(json.dumps(dict(adapter=args.claude_route, model=fable.MODEL, task=args.task, tools=[],
                                  planned_trials=1, deadlines_seconds=fable.DEADLINES, requalifies=args.requalify_timeout,
                                  requires='first-party Max/Ultra login and explicit no-overage confirmation')))
            return
        if args.execute != 1 or not args.confirm_no_overage:
            raise ValueError('requires --execute 1 and --confirm-no-overage; no automated billing cap')
        with bench.exclusive(), closing(bench.ledger()) as db:
            fable.calibration(db, profiles[0], args.task, args.claude_route, args.requalify_timeout)
        return
    adapter = 'SWE-Lancer proposal selection, no repository or tools' if args.task in task.MANAGER else 'one-shot, no tools'
    replay = None
    if args.replay:
        if profiles[0]['role'] != 'user' or any(p['packages'] for p in profiles):
            raise ValueError('replay requires the User role without packages')
        replay = visual.read(args.replay)
        names = list(replay)
        adapter = 'Shopping outcome replay, three screenshots, no navigation or tools'
    if args.task in task.REVIEWS:
        if any(p['packages'] for p in profiles):
            raise ValueError('MCP evidence checks do not allow package overrides')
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
        raise ValueError('no qualified live adapter for this role/package combination')
    trials = (trial for i, name in enumerate(names)
              for trial in bench.plan(profiles if i % 2 == 0 else profiles[::-1], args.repeats, name,
                                      replay[name] if replay else None))
    bench.run_trials(trials, args.execute, replay)


def check(request):
    if request == ['browser']:
        import preview_check
        print(preview_check.check())
        return
    if request and request != ['evidence']:
        raise ValueError('check accepts browser, evidence or no arguments')
    print(evidence.check(), flush=True)
    if not request:
        for name in sorted(task.TASKS):
            print(task.controls(name), flush=True)
        for key in ['nicobailon', 'tintinweb']:
            for nested in (False, True):
                print(delegation.run(key, nested), flush=True)


def cli():
    os.umask(0o077)
    args = parser().parse_args()
    if args.entry in PROFILES['observers']:
        viewport.launch(args)
    elif args.entry == 'role-suite':
        import role_suite
        print(json.dumps(role_suite.run(args)))
    elif args.entry == 'compare':
        compare(args)
    elif args.entry == 'check':
        check(args.request)
    elif args.entry == 'map':
        project.mapping()
    elif args.entry == 'roles':
        for name in PROFILES['roles']:
            p = resolve(name)
            print(f"{name:15} {p['model']:35} {p['effort']}")
    elif args.entry == 'limits':
        limits.report(args.request)
    elif args.entry == 'crosscheck':
        if len(args.engineers) > 8:
            raise ValueError('crosscheck accepts up to eight Engineer IDs')
        with closing(bench.ledger()) as db:
            print(json.dumps(bench.crosscheck(db, args.tester, args.engineers), indent=2))
    elif args.entry == 'acknowledge':
        with bench.exclusive(), closing(bench.ledger()) as db:
            bench.acknowledge(db, args.trial)
        print('marked reviewed; not retried')
    elif args.entry in ('report', 'summary'):
        with closing(bench.ledger()) as db:
            print(json.dumps(bench.report(db) if args.entry == 'report' else bench.summary(db), indent=2))
    elif args.entry == 'pair':
        profiles = pair.participants()
        if args.execute is None:
            print(json.dumps(dict(roles=profiles, steps=pair.STEPS, tools=[]), indent=2))
        elif not (sys.stdin.isatty() and sys.stdout.isatty()):
            raise ValueError('pair requires per-turn approval from a terminal')
        else:
            pair.interactive(' '.join(args.request), profiles)


if __name__ == '__main__':
    try:
        cli()
    except subprocess.TimeoutExpired as exc:
        sys.exit(f'pi-bench: subprocess timed out after {exc.timeout}s; review any open claim before continuing')
    except subprocess.SubprocessError:
        sys.exit('pi-bench: subprocess failed; command and output withheld')
    except (ValueError, RuntimeError, OSError, EOFError) as exc:
        sys.exit(f'pi-bench: {exc}')
