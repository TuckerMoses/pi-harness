"""Run the tests side by side: run.py [PATTERN ...] keeps tests whose ID contains one of them.

Each test gets its own process, home and temporary directory. A failure is never retried,
because that would hide a race.
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

TESTS = Path(__file__).parent
LIMIT = 600  # Seconds. Only for a test that hangs.
# These take longest, so start them first instead of waiting for one at the end.
SLOW = ['test_pi_pkg', 'test_fold', 'test_recovery', 'test_native', 'test_fable']


def ids(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from ids(item)
        else:
            yield item.id()


def run(test):
    with TemporaryDirectory() as tmp:
        home = Path(tmp, 'home')
        home.mkdir()
        path = os.pathsep.join(filter(None, [str(TESTS), os.environ.get('PYTHONPATH')]))
        start = time.monotonic()
        try:
            proc = subprocess.run([sys.executable, '-B', '-m', 'unittest', '-v', test], cwd=tmp, timeout=LIMIT,
                                  env=dict(os.environ, HOME=str(home), TMPDIR=tmp, PYTHONPATH=path),
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            code, output = proc.returncode, proc.stdout
        except subprocess.TimeoutExpired as error:
            code, output = 1, (error.stdout or b'') + f'\nFAIL: {test}: no result after {LIMIT} s\n'.encode()
    return code, output.decode(errors='replace'), time.monotonic() - start


def main(patterns):
    loader = unittest.TestLoader()
    tests = list(ids(loader.discover(str(TESTS))))
    if loader.errors:
        sys.exit('\n'.join(loader.errors))
    tests = [t for t in tests if not patterns or any(p in t for p in patterns)]
    if not tests:
        sys.exit('No test matches')
    tests.sort(key=lambda t: next((n for n, module in enumerate(SLOW) if t.startswith(module)), len(SLOW)))
    # Half the threads: nearly as fast as all of them, and two agents can test at once.
    jobs = int(os.environ.get('TEST_JOBS') or max(1, os.cpu_count() // 2))
    start, failed, skipped = time.monotonic(), [], 0
    with ThreadPoolExecutor(jobs) as pool:
        waiting = {pool.submit(run, test): test for test in tests}
        for done in as_completed(waiting):
            test, (code, output, took) = waiting[done], done.result()
            skip = not code and output.rstrip().endswith(')')  # "OK (skipped=1)"
            skipped += skip
            print(f"{test} ... {'FAIL' if code else 'skipped' if skip else 'ok'} ({took:.1f} s)", flush=True)
            if code:
                failed.append(test)
                print(output, flush=True)
    print(f'\nRan {len(tests)} tests in {time.monotonic() - start:.1f} s, {jobs} at a time')
    if failed:
        sys.exit(f'FAILED ({len(failed)}): ' + ' '.join(sorted(failed)))
    print(f'OK (skipped={skipped})' if skipped else 'OK')


if __name__ == '__main__':
    main(sys.argv[1:])
