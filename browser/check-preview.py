"""Offline checks: pass the two built server executables, redirect stdout to a PNG."""
import base64
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


HTML = '''<!doctype html><title>Signal deck</title>
<link rel="stylesheet" href="/assets/deck.css?v=1">
<script defer src="./assets/deck.js"></script>
<h1>Signal deck</h1><button>Send beacon</button>'''
CSS = '''body { background: #162939; color: #fff4d3; font: 20px sans-serif; text-align: center; }
h1 { margin-top: 105px; }
button { position: absolute; top: 205px; left: 285px; width: 230px; height: 70px;
  font: inherit; border: 0; border-radius: 18px; color: #122734; background: #fdcb78; }
.sent { background: #92e6c3; }'''
JS = '''const button = document.querySelector('button');
button.onclick = () => { button.className = 'sent'; button.textContent = 'Beacon sent'; };'''


def demo(root):
    (root / 'assets').mkdir(parents=True)
    (root / 'index.html').write_text(HTML)
    (root / 'assets/deck.css').write_text(CSS)
    (root / 'assets/deck.js').write_text(JS)


def negatives(exe, tmp):
    def reject(*args):
        p = subprocess.run([exe, *args], input=b'', capture_output=True, timeout=5)
        assert p.returncode and not p.stdout
        assert p.stderr.startswith(b'browser preview refused:' if len(args) == 1 else b'usage:')
        assert os.fsencode(tmp) not in p.stderr

    root = tmp / 'public'
    demo(root)
    reject()
    reject(root, root)
    reject('invalid://not-a-directory')
    reject(root / 'index.html')
    reject(root / 'assets')
    alias = tmp / 'alias'
    alias.symlink_to(root, target_is_directory=True)
    reject(alias)
    parent = tmp / 'parent'
    parent.symlink_to(tmp, target_is_directory=True)
    reject(parent / 'public')
    for name, data in [('.env', ''), ('private.js', ''), ('app.js.map', '{}'), ('package.json', '{}'),
                       ('app.js', '//# sourceMappingURL=data:...'), ('app.js', 'const apiKey = "demo"'),
                       ('bad.png', 'not an image'), ('large.css', ' ' * ((4 << 20) + 1))]:
        path = root / 'assets' / name
        path.write_text(data)
        reject(root)
        path.unlink()
    bad = root / 'asset.js'
    bad.symlink_to(root / 'assets/deck.js')
    reject(root)
    bad.unlink()
    os.link(root / 'assets/deck.js', bad)
    reject(root)
    bad.unlink()
    os.mkfifo(bad)
    reject(root)
    bad.unlink()
    for i in range(4):
        with (root / f'big{i}.js').open('wb') as f:
            f.truncate(4 << 20)
    reject(root)
    for path in root.glob('big*.js'):
        path.unlink()
    for i in range(257):
        (root / f'{i}.css').touch()
    reject(root)
    print('invalid arguments, names, types, links, FIFO, markers and limits refused', file=sys.stderr)


def mutation(tmp):
    # Change a later pathname after inventory but before its bytes are read.
    # The pinned inode must supply the bytes, and the transaction must fail.
    root = tmp / 'changing'
    demo(root)
    outside = tmp / 'different.js'
    outside.write_text('not part of the selected directory')
    spec = importlib.util.spec_from_file_location('snapshot', Path(__file__).with_name('snapshot.py'))
    snapshot = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(snapshot)
    original = snapshot.asset
    read = []

    def replace(ext, data):
        if ext == 'css':
            script = root / 'assets/deck.js'
            script.unlink()
            script.symlink_to(outside)
        if ext == 'js':
            read.append(data)
        return original(ext, data)

    snapshot.asset = replace
    try:
        snapshot.freeze(str(root))
    except snapshot.Rejected as error:
        assert 'changed' in str(error) and read == [JS.encode()]
    else:
        raise AssertionError('accepted changed inputs')
    print('mid-capture replacement not followed; changed inventory refused', file=sys.stderr)


def exercise(exe, frontend, root):
    demo(root)
    env = {'PATH': '/absent', 'HOME': '/absent', 'BROWSER_PROFILE': 'user' if frontend else 'frontend'}
    with subprocess.Popen([exe, root], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env=env) as p:
        def send(method, params=None, notify=False):
            msg = {'jsonrpc': '2.0', 'method': method, 'params': params or {}}
            if not notify:
                msg['id'] = 1
            p.stdin.write(json.dumps(msg).encode() + b'\n')
            p.stdin.flush()
            if not notify:
                line = p.stdout.readline()
                if not line:
                    raise RuntimeError(p.stderr.read(512))
                return json.loads(line)['result']

        def tool(name, **args):
            return send('tools/call', {'name': name, 'arguments': args})

        def image(name, **args):
            result = tool(name, **args)
            assert set(result) == {'content'}
            block, = result['content']
            assert set(block) == {'type', 'mimeType', 'data'} and block['type'] == 'image'
            assert block['mimeType'] == 'image/png'
            return base64.b64decode(block['data'], validate=True)

        hello = send('initialize', {'protocolVersion': '2025-11-25', 'capabilities': {},
                                    'clientInfo': {'name': 'preview-check', 'version': '1'}})
        assert set(hello['capabilities']) == {'tools'}
        send('notifications/initialized', notify=True)
        # Browser startup is lazy. Remove every source byte *before* the first action.
        shutil.rmtree(root)
        expected = ['click_xy', 'screenshot'] + (['click_ref', 'snapshot'] if frontend else [])
        assert sorted(t['name'] for t in send('tools/list')['tools']) == sorted(expected)
        assert tool('browser_navigate')['isError'] and tool('screenshot', filename='demo.png')['isError']
        before = image('screenshot')
        if frontend:
            tree = tool('snapshot')['content'][0]['text']
            ref = re.search(r'button "Send beacon"[^\n]*\[ref=(e\d+)\]', tree)[1]
            after = image('click_ref', ref=ref)
            assert 'button "Beacon sent"' in tool('snapshot')['content'][0]['text']
        else:
            assert tool('snapshot')['isError'] and tool('click_ref', ref='e1')['isError']
            after = image('click_xy', x=400, y=240)
        assert before != after and after == image('screenshot')
        p.stdin.close()
        assert p.wait(timeout=8) == 0 and not p.stderr.read()
        return before, after


if __name__ == '__main__':
    user, frontend = sys.argv[1:]
    with TemporaryDirectory() as tmp:
        negatives(user, Path(tmp))
        mutation(Path(tmp))
        root = Path(tmp, 'public export')
        frames = exercise(user, False, root)
        assert exercise(frontend, True, root) == frames
        print('both roles: frozen HTML/CSS/JS, exact tools, matching click and frames', file=sys.stderr)
        sys.stdout.buffer.write(frames[1])
