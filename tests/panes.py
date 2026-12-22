"""Operator-only disposable Herdr integration. Not a unit test or a live-server command."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer


CORE = os.environ.get('PANES_CORE') == '1'


def hc(*args, raw=False):
    p = subprocess.run(['herdr-core', args[0], *([] if raw or args[0] == 'server' else ['--json']), *args[1:]], text=True, capture_output=True, timeout=40)
    if p.returncode:
        raise RuntimeError(f'hc {args[0]}: {p.stderr[-600:]}')
    return p.stdout if raw or args[0] == 'server' else json.loads(p.stdout or 'null')


def sandbox():
    home = Path.home()
    if CORE:
        # A private mount, network and PID namespace: the operator's Core socket is not there.
        if (home != Path('/tmp/test') or os.getenv('HC_TERMINAL_ID') or Path('/run/user').exists() or
                not os.environ['XDG_RUNTIME_DIR'].startswith('/tmp/test/') or (home / '.pi').exists()):
            raise RuntimeError('requires the sealed Core sandbox')
        hc('server', 'start')
        return home
    if (os.environ.get('HIGHWIND_SANDBOX') != '1' or home.parent != Path('/tmp') or
            not home.name.startswith('dfs.') or os.getenv('HERDR_ENV') or os.getenv('HERDR_SOCKET_PATH') or
            (home / '.pi/agent/auth.json').exists()):
        raise RuntimeError('requires a clean Highwind --sandbox --herdr --no-attach home')
    if str(home) + '/' not in herdr('status', 'server', raw=True):
        raise RuntimeError('not the disposable server')
    return home


def herdr(*args, raw=False):
    p = subprocess.run(['herdr', *args], text=True, capture_output=True, timeout=40, check=True)
    return p.stdout if raw else json.loads(p.stdout)['result']


def wait(check, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(.15)
    raise TimeoutError('missing expected pane event')


if __name__ == '__main__':
    home = sandbox()
    package, low, src = map(Path, sys.argv[1:4])
    os.environ['TEST_NATIVE'] = str(package)
    os.environ['TEST_LOW'] = str(low)
    lookup = (package / 'index.ts').read_text().split("execFileSync('")[1].split("'")[0]
    os.environ['PI_HARNESS_RUNTIME'] = Path(lookup).read_text().split('export PI_HARNESS_RUNTIME=')[1].splitlines()[0]
    sys.path.insert(0, str(src))
    from test_native import RUNTIME, Probe, stage
    import native

    def scout(reset=False):
        snapshot = native.defaults(mixed, True)
        native.persist(dict(panes=True, fable=mixed, expected=snapshot['revision'],
                            change=dict(role='scout', model='sol', effort='medium', reset=reset)))
    auto = 'pi-automode' in json.loads((Path(RUNTIME['project']) / 'extensions/pi-permission-system/config.json')
                                      .read_text()).get('authorizerChain', [])
    expanded = "const expanded = 'true'" in (package / 'index.ts').read_text()
    # Optional second launch: a scripted CLI must see the configured Claude
    # child ID/effort, not the OpenAI bootstrap in the static worker card.
    mixed = RUNTIME.get('modelPreset') == 'claude'
    if mixed:
        # The test fixture module imports the standalone task registry.
        RUNTIME.update({k: v for k, v in json.loads(Path(sys.argv[4]).read_text()).items() if k not in RUNTIME})
        from test_fable import fixture_cli
        cli = home / '.local/bin/claude'
        assert not os.path.lexists(cli) and cli.resolve() == cli
        fixture_cli(cli, native=True)
    release = threading.Event()
    (home / 'fixture.txt').write_text('EVIDENCE_OK')

    class Capture(Probe):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            model = req['model']
            tools = sorted(t['function']['name'] for t in req.get('tools', []))
            text = str(req['messages'])
            if auto and model == 'gpt-6-luna' and not tools:
                if not server.reviews:
                    assert 'TRACE_PARITY' in text and 'subagent' in text
                elif server.reviews == 1 and expanded:
                    assert 'CHECK_PANE' in text and 'bash' in text and 'PARENT_PRIVATE' not in text
                else:
                    assert mixed and 'VERIFY_CLAUDE' in text and 'subagent' in text
                server.reviews += 1
                return self.respond(req, None, '0')
            markers = [key for key in ['SHARED_CONTRACT', 'OWNER_TO_SCOUT', 'SCOUT_REPORT', 'TRACE_PARITY',
                                       'PARENT_PRIVATE', 'Keep one writer', 'Locate evidence', 'CHECK_PANE'] if key in text]
            print(model, tools, markers, flush=True)
            server.history.append((model, tools, markers))
            if len(server.history) > 10:
                self.send_error(400)
                return
            call = None
            if len(server.history) == 1:
                scout()  # Update after parent selection, before the new pane is launched.
                call = 'subagent', {'name': 'Scout', 'agent': 'scout', 'task': 'TRACE_PARITY'}
            if mixed and model == 'gpt-6.3-astra' and 'SCOUT_REPORT' in text and not server.sent:
                server.sent = True
                call = 'subagent', {'name': 'Engineer', 'agent': 'engineer', 'task': 'VERIFY_CLAUDE',
                                    'model': 'opus', 'thinking': 'high'}  # Not the role default.
            if model == 'gpt-6.2-sol':
                if 'OWNER_TO_SCOUT' not in text:
                    scout(reset=True)  # Existing child must keep its selected model.
                    # Hold a real in-flight request until the operator sends a steer.
                    release.wait(12)
                    call = ('bash', {'command': 'expr CHECK_PANE'}) if expanded else ('read', {'path': 'fixture.txt'})
                elif expanded and sum(m == model for m, _, _ in server.history) == 2:
                    assert any(m['role'] == 'tool' and 'CHECK_PANE' in str(m['content']) for m in req['messages'])
                elif 'SCOUT_REPORT' in text and sum(m == model for m, _, _ in server.history) == 3:
                    # The host asks for completion after the text report. A bare done
                    # before any assistant text closed a pane with no report.
                    call = 'subagent_done', {}
            try:
                self.respond(req, call, 'SCOUT_REPORT' if model == 'gpt-6.2-sol' else 'ACK')
            except BrokenPipeError:
                # Some hosts close the child while a post-done turn is in flight.
                print('child response pipe closed', flush=True)

    with ThreadingHTTPServer(('127.0.0.1', 0), Capture) as server:
        server.history = []
        server.reviews = 0
        server.sent = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        (home / '.pi/agent/AGENTS.md').unlink(missing_ok=True)
        agent = stage(home, server.server_port, approved=not auto)
        if mixed:
            native.persist(dict(panes=True, fable=True, expected=native.defaults(True, True)['revision'],
                                change=dict(role='orchestrator', model='astra', effort='high')))
        (agent / 'extensions/herdr-agent-state.ts').symlink_to(RUNTIME['herdr'])
        (agent / 'herdr-agents').mkdir()
        (agent / 'herdr-agents/config.json').write_text(json.dumps({
            'herdr': {'backend': 'auto'}, 'spawning': {'maxDepth': 1}, 'persistent': {'maxAgents': 2},
        }))
        settings = json.loads((agent / 'settings.json').read_text())
        settings.update(defaultProvider='openai', defaultModel='gpt-6.3-astra', lastChangelogVersion='1.10.0')
        (agent / 'settings.json').write_text(json.dumps(settings))
        if CORE:
            started = hc('run', '--bg', '--name', 'mainprobe', '--no-parent', 'pi')
            pane = started.get('terminal', started)['address']
        else:
            pane = herdr('workspace', 'create')['root_pane']['pane_id']
        prefix = pane.split(':')[0] + ':'

        def panes(*finished):
            if CORE:
                listed = hc('ls', *finished)
                return [dict(pane_id=t['address'], agent_status='working')  # The fixture request shows the real state.
                        for t in (listed['terminals'] if isinstance(listed, dict) else listed)]
            return [p for p in herdr('pane', 'list')['panes'] if p['pane_id'].startswith(prefix)]

        def prompt(target, text):
            if not CORE:
                return herdr('agent', 'prompt', target, text)
            deadline = time.monotonic() + 10
            while True:
                try:
                    return hc('send', target, text)
                except RuntimeError as error:  # Core types nothing until a new terminal settles.
                    if 'still starting' not in str(error) or time.monotonic() > deadline:
                        raise
                time.sleep(.3)

        try:
            time.sleep(5 if CORE else 1)
            if not CORE:
                herdr('agent', 'start', 'mainprobe', '--kind', 'pi', '--pane', pane)
            prompt(pane if CORE else 'mainprobe', 'Coordinate the project. PARENT_PRIVATE')
            child = wait(lambda: next((p['pane_id'] for p in panes() if p['pane_id'] != pane and
                                      p.get('agent_status') == 'working' and any(
                                          m == 'gpt-6.2-sol' for m, _, _ in server.history)), None))
            prompt(child, 'OWNER_TO_SCOUT')
            time.sleep(.6)
            release.set()
            wait(lambda: any('SCOUT_REPORT' in flags and m == 'gpt-6.3-astra' for m, _, flags in server.history))
            workers = [(tools, flags) for m, tools, flags in server.history if m == 'gpt-6.2-sol']
            assert 'OWNER_TO_SCOUT' not in workers[0][1] and 'OWNER_TO_SCOUT' in workers[1][1]
            assert all('OWNER_TO_SCOUT' not in flags for m, _, flags in server.history if m == 'gpt-6.3-astra')
            assert all('PARENT_PRIVATE' not in flags and 'SHARED_CONTRACT' in flags and 'Locate evidence' in flags
                       and set(tools) == {'read', 'grep', 'ls', 'find', 'caller_ping', 'subagent_done'} | ({'bash'} if expanded else set())
                       for tools, flags in workers)
            if mixed:
                wait(lambda: (home / 'fixture-launch').exists())
                assert (home / 'fixture-model').read_text() == 'claude-opus-5-6'
                assert (home / 'fixture-launch').read_text() == 'high'
                assert native.defaults(True, True)['roles']['engineer'] == {
                    'model': 'claude-bridge/claude-sonnet-5-6', 'effort': 'medium'}
                print('PASS: the lead launched a scripted Opus 5.6 high Engineer without changing its default')
            assert server.reviews == int(auto) + int(expanded) + int(mixed and auto)
            print('PASS: isolated owner-to-child and child-to-parent delivery, auto reviews:', server.reviews)
        except Exception:
            for item in panes(*['--all'] * CORE):
                print(hc('read', item['pane_id'], raw=True)[-1700:] if CORE else
                      herdr('pane', 'read', item['pane_id'], '--source', 'recent-unwrapped', '--lines', '40', raw=True)[-1700:])
            raise
        finally:
            release.set()
            server.shutdown()
