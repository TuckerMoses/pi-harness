"""Offline, disposable WebArena-Verified Shopping task 431 reference runs."""
import argparse
import base64
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

DIGEST = '3e8cb9b945ea9b1c94ab26dba53e8d12dd0406abbf4bf686fd3bb2b6a5908feb'
IMAGE = 'a5b6fb47ee9f378ceca18e32261a92a8964f0ccfb9f1d3741ce3a0e2d990839d'
CONTROLLER = '/var/www/magento2/vendor/magento/module-checkout/Controller/Cart/Add.php'
PATCH = '''
from pathlib import Path
import hashlib, sys
p = Path(sys.argv[1])
src = p.read_bytes()
if hashlib.sha256(src).hexdigest() != '4c3417a41cfbf426c6bb66de3bf10b9e4adcf78c1e5eba16fdbbe1a0809de565':
    raise SystemExit('unexpected Shopping controller')
needle = b'$this->cart->save();'
if src.count(needle) != 1:
    raise SystemExit('ambiguous mutation')
if sys.argv[2] == 'mutant':
    p.write_bytes(src.replace(needle, b'/* persist omitted */'))
'''


def private_dir(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid() or path.stat().st_mode & 0o077:
        raise ValueError(f'expected private directory: {path}')
    return path


class Lab:
    def __init__(self, state):
        state = private_dir(state).resolve()
        self.env = {'PATH': os.environ['PATH']}
        for key, name in [('HOME', 'home'), ('XDG_RUNTIME_DIR', 'run'), ('XDG_CONFIG_HOME', 'xdg'),
                          ('XDG_CACHE_HOME', 'cache'), ('TMPDIR', 'tmp')]:
            self.env[key] = str(private_dir(state / name))
        self.pod = ['podman', '--root', str(private_dir(state / 'root')), '--runroot', str(state / 'run/podman'),
                    '--storage-driver=overlay', '--cgroup-manager=cgroupfs', '--events-backend=file']
        if self.run('info', '--format', '{{.Host.Security.Rootless}}') != 'true':
            raise RuntimeError('rootless Podman required')

    def run(self, *args, timeout=30, data=None):
        return subprocess.run([*self.pod, *args], env=self.env, check=True, text=True, input=data or '',
                              stdout=subprocess.PIPE, timeout=timeout).stdout.strip()

    def load(self, directory):
        directory = directory.resolve(strict=True)
        manifest = (directory / 'manifest.json').read_bytes()
        if hashlib.sha256(manifest).hexdigest() != DIGEST:
            raise ValueError('wrong image manifest')
        source = json.loads(manifest)
        for blob in [source['config'], *source['layers']]:
            key = blob['digest'].removeprefix('sha256:')
            path = directory / key
            if path.is_symlink() or not path.is_file():
                raise ValueError('expected a regular blob')
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != key:
                    raise ValueError('image verification failed')
        # Local unsigned dir transport only, already verified above. No registry policy change.
        policy = private_dir(Path(self.env['HOME']) / '.config/containers') / 'policy.json'
        policy.write_text(json.dumps({'default': [{'type': 'reject'}], 'transports': {
            'dir': {str(directory): [{'type': 'insecureAcceptAnything'}]}}}))
        try:
            self.run('pull', 'dir:' + str(directory), timeout=900)
        finally:
            policy.unlink()
        self.verify()

    def verify(self):
        if self.run('image', 'inspect', IMAGE, '--format', '{{.Digest}}') != 'sha256:' + DIGEST:
            raise ValueError('wrong local image')

    @contextmanager
    def driver(self, arm):
        container = self.run('run', '--pull=never', '-d', '--network=none', '--security-opt=no-new-privileges',
                             '--pids-limit=384', '--memory=4g', '--cpus=2', '--timeout=240', '--log-opt=max-size=4mb', IMAGE)
        try:
            if self.run('inspect', '--format', '{{.HostConfig.NetworkMode}}', container) != 'none':
                raise RuntimeError('unexpected network')
            self.run('exec', '-i', container, 'python3', '-', CONTROLLER, arm, data=PATCH)
            self.run('exec', container, 'php', '-l', CONTROLLER)
            for _ in range(24):
                try:
                    code = self.run('exec', container, 'curl', '-s', '--max-time', '3', '-o', '/dev/null',
                                    '-w', '%{http_code}', '-H', 'Host: localhost:7770', 'http://127.0.0.1:80/')
                    if code == '200':
                        break
                except subprocess.CalledProcessError:
                    pass
                time.sleep(1)
            else:
                raise RuntimeError('storefront not ready')
            pid = int(self.run('inspect', '--format', '{{.State.Pid}}', container))
            if pid <= 1:
                raise RuntimeError('storefront exited')
            yield ['unshare', 'nsenter', f'--net=/proc/{pid}/ns/net', '--',
                   os.environ['SHOP_DRIVER'], os.readlink('/proc/self/ns/net')]
        finally:
            self.run('rm', '--force', '--time', '0', container)

    def observe(self, arm):
        with self.driver(arm) as args:
            return json.loads(self.run(*args, timeout=90))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state', required=True, type=Path, help='dedicated private rootless storage')
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--load', type=Path, help='verified local skopeo dir: image')
    action.add_argument('--check', type=Path, help='new directory for reference evidence')
    args = parser.parse_args()
    if os.getuid() == 0:
        parser.error('do not run as root')
    os.umask(0o077)
    lab = Lab(args.state)
    if args.load:
        lab.load(args.load)
        return
    lab.verify()
    args.check.mkdir(mode=0o700)
    records = []
    for arm in ('clean', 'mutant', 'restored'):
        observed = lab.observe(arm)
        images = observed.pop('images')
        for index, (key, image) in enumerate(zip(('before', 'confirmation', 'reopened'), images, strict=True)):
            data = base64.b64decode(image, validate=True)
            if hashlib.sha256(data).hexdigest() != observed['screenshots'][key]:
                sys.exit('image checksum mismatch')
            (args.check / f'{arm}-{index}.png').write_bytes(data)
        records.append(dict(arm=arm, **observed))
        print(json.dumps(records[-1]), flush=True)
        if not (observed['successMessage'] and observed['correctProductEndpoint'] and observed['expectedForm']
                and observed['persisted'] == (arm != 'mutant')):
            sys.exit('fault did not reproduce or control was broken')
    (args.check / 'reference.json').write_text(json.dumps(records, indent=2))


if __name__ == '__main__':
    main()
