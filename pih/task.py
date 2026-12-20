"""Run the pinned TBLite JSONL task without a mutable Docker image or test installer."""
import json
from pathlib import Path
import resource
import subprocess
from tempfile import TemporaryDirectory

from profiles import RUNTIME

FIXTURES = json.loads(Path(RUNTIME['qualification']).read_text())
TASKS = {**RUNTIME['tasks'], **{key: {'role': item['role'], 'revision': RUNTIME['qualification'].split('/')[-1]}
                               for key, item in FIXTURES.items()}}
OUTPUTS = {'jsonl-aggregator': 'aggregates.json', 'monorepo-changelog-cli': 'changelog_gen.py'}
DEFAULT = 'jsonl-aggregator'


def role(name):
    return TASKS[name].get('role', 'engineer')


def matches(answer, name):
    # Compare JSON with exact types (in particular, True is not an integer).
    try:
        return json.dumps(json.loads(answer)) == json.dumps(FIXTURES[name]['expected'])
    except (ValueError, RecursionError):
        return False


def isolate(paths):
    args = [RUNTIME['bwrap'], '--unshare-user', '--unshare-all', '--new-session', '--die-with-parent',
            '--disable-userns', '--clearenv', '--setenv', 'HOME', '/tmp',
            '--setenv', 'PATH', RUNTIME['tools'], '--setenv', 'LANG', 'C.UTF-8',
            '--dev', '/dev', '--proc', '/proc', '--size', '67108864', '--tmpfs', '/tmp',
            '--symlink', RUNTIME['shell'], '/bin/bash', '--symlink', '/bin/bash', '/bin/sh']
    for path in Path(paths).read_text().splitlines():
        args += ['--ro-bind', path, path]
    return args


def limits():
    for key, size in [(resource.RLIMIT_FSIZE, 8 << 20), (resource.RLIMIT_AS, 1024 << 20),
                      (resource.RLIMIT_CPU, 30), (resource.RLIMIT_NOFILE, 128)]:
        resource.setrlimit(key, (size, size))


def compute(program, name=DEFAULT):
    if name in FIXTURES:
        return program
    # No writable host mounts. Only return the bounded result file; nothing
    # created by the program (plugins, symlinks, etc.) reaches the grader.
    args = isolate(RUNTIME['paths']) + ['--size', '33554432', '--tmpfs', '/app', '--chdir', '/app']
    if 'inputs' in TASKS[name]:
        for path in sorted(Path(TASKS[name]['inputs']).glob('records_*.jsonl')):
            args += ['--ro-bind', str(path), '/app/' + path.name]
    args += ['--', '/bin/bash', '-c',
             'bash -s >/dev/null || exit 10; test -f "$1" || exit 11; head -c 65537 "$1"', 'grader', OUTPUTS[name]]
    proc = subprocess.run(args, input=program, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          env={}, timeout=45, preexec_fn=limits)
    if proc.returncode not in (0, 10, 11):
        raise RuntimeError(f'sandbox failed ({proc.returncode})')
    if proc.returncode or len(proc.stdout) > 65536:
        return b''
    return proc.stdout


def grade(output, name=DEFAULT):
    if name in FIXTURES:
        return matches(output, name)
    with TemporaryDirectory() as tmp:
        args = isolate(RUNTIME['verifierPaths']) + ['--dir', '/app', '--chdir', '/app',
                '--setenv', 'PATH', RUNTIME['tools'] + ':' + RUNTIME['git'],
                '--ro-bind', TASKS[name]['verifier'], '/tests/test_outputs.py']
        if output:
            result = Path(tmp, OUTPUTS[name])
            result.write_bytes(output)
            args += ['--ro-bind', str(result), '/app/' + result.name]
        args += ['--', RUNTIME['verifierPython'], '-I', '-B', '-m', 'pytest', '-p', 'no:cacheprovider',
                 '-q', '/tests/test_outputs.py']
        proc = subprocess.run(args, capture_output=True, env={}, timeout=20, preexec_fn=limits)
        if proc.returncode not in (0, 1):
            raise RuntimeError(f'verifier failed ({proc.returncode})')
        return proc.returncode == 0


def controls(name):
    if name in FIXTURES:
        positive = json.dumps(FIXTURES[name]['expected']).encode()
        if not grade(positive, name) or grade(b'null', name) or grade(b'not json', name):
            raise RuntimeError(f'{name}: failed exact scoring controls')
        return f'{name}: exact scoring controls passed'
    if grade(compute(b':', name), name) or grade(b'{}', name):
        raise RuntimeError(f'{name}: negative control passed: quarantine task')
    if not grade(compute(Path(TASKS[name]['oracle']).read_bytes(), name), name):
        raise RuntimeError(f'{name}: reference failed: quarantine task')
    return f'{name}: no-op and malformed rejected, upstream oracle passed'


def prompt(name):
    if name in FIXTURES:
        return FIXTURES[name]['prompt']
    spec = TASKS[name]
    hint = ''
    if 'inputs' in spec:
        with (Path(spec['inputs']) / 'records_1.jsonl').open() as file:
            hint = '\nFirst input record: ' + file.readline().strip()
    return (Path(spec['instruction']).read_text() + hint +
            '\nThis is a one-shot code task. Return only a Bash script to run in /app, no prose. '
            'Python 3.13 standard library is available via python3. The grader executes the script.')
