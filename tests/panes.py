"""Operator-only disposable Herdr integration. Not a unit test or a live-server command."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer


def sandbox():
    home = Path.home()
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
    package, low, src = map(Path, sys.argv[1:])
    os.environ['TEST_NATIVE'] = str(package)
    os.environ['TEST_LOW'] = str(low)
    lookup = (package / 'index.ts').read_text().split("execFileSync('")[1].split("'")[0]
    os.environ['PI_HARNESS_RUNTIME'] = Path(lookup).read_text().split('export PI_HARNESS_RUNTIME=')[1].splitlines()[0]
    sys.path.insert(0, str(src))
    from test_native import RUNTIME, Probe, stage
    auto = 'pi-automode' in json.loads((Path(RUNTIME['project']) / 'extensions/pi-permission-system/config.json')
                                      .read_text()).get('authorizerChain', [])
    release = threading.Event()
    (home / 'fixture.txt').write_text('EVIDENCE_OK')

    class Capture(Probe):
        def do_POST(self):
            req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            model = req['model']
            tools = sorted(t['function']['name'] for t in req.get('tools', []))
            text = str(req['messages'])
            if auto and model == 'gpt-6-luna' and not tools:
                assert 'TRACE_PARITY' in text and 'subagent' in text
                server.reviews += 1
                return self.respond(req, None, '0')
            markers = [key for key in ['SHARED_CONTRACT', 'OWNER_TO_SCOUT', 'SCOUT_REPORT', 'TRACE_PARITY',
                                       'PARENT_PRIVATE', 'Keep one writer', 'Locate evidence'] if key in text]
            print(model, tools, markers, flush=True)
            server.history.append((model, tools, markers))
            if len(server.history) > 10:
                self.send_error(400)
                return
            call = None
            if len(server.history) == 1:
                call = 'subagent', {'name': 'Scout', 'agent': 'scout', 'task': 'TRACE_PARITY'}
            if model == 'gpt-6-luna':
                if 'OWNER_TO_SCOUT' not in text:
                    # Hold a real in-flight request until the operator sends a steer.
                    release.wait(12)
                    call = 'read', {'path': 'fixture.txt'}
                elif 'SCOUT_REPORT' in text and sum(m == model for m, _, _ in server.history) == 3:
                    # The host asks for completion after the text report. A bare done
                    # before any assistant text closed a pane with no report.
                    call = 'subagent_done', {}
            try:
                self.respond(req, call, 'SCOUT_REPORT' if model == 'gpt-6-luna' else 'ACK')
            except BrokenPipeError:
                # Some hosts close the child while a post-done turn is in flight.
                print('child response pipe closed', flush=True)

    with ThreadingHTTPServer(('127.0.0.1', 0), Capture) as server:
        server.history = []
        server.reviews = 0
        threading.Thread(target=server.serve_forever, daemon=True).start()
        (home / '.pi/agent/AGENTS.md').unlink(missing_ok=True)
        agent = stage(home, server.server_port, approved=not auto)
        (agent / 'extensions/herdr-agent-state.ts').symlink_to(RUNTIME['herdr'])
        (agent / 'herdr-agents').mkdir()
        (agent / 'herdr-agents/config.json').write_text(json.dumps({
            'herdr': {'backend': 'legacy'}, 'spawning': {'maxDepth': 1}, 'persistent': {'maxAgents': 2},
        }))
        settings = json.loads((agent / 'settings.json').read_text())
        settings.update(defaultProvider='openai', defaultModel='gpt-6.3-astra', lastChangelogVersion='1.10.0')
        (agent / 'settings.json').write_text(json.dumps(settings))
        pane = herdr('workspace', 'create')['root_pane']['pane_id']
        prefix = pane.split(':')[0] + ':'

        def panes():
            return [p for p in herdr('pane', 'list')['panes'] if p['pane_id'].startswith(prefix)]

        try:
            time.sleep(1)
            herdr('agent', 'start', 'mainprobe', '--kind', 'pi', '--pane', pane)
            herdr('agent', 'prompt', 'mainprobe', 'Coordinate the project. PARENT_PRIVATE')
            child = wait(lambda: next((p['pane_id'] for p in panes() if p['pane_id'] != pane and
                                      p.get('agent_status') == 'working' and any(
                                          m == 'gpt-6-luna' for m, _, _ in server.history)), None))
            herdr('agent', 'prompt', child, 'OWNER_TO_SCOUT')
            time.sleep(.6)
            release.set()
            wait(lambda: any('SCOUT_REPORT' in flags and m == 'gpt-6.3-astra' for m, _, flags in server.history))
            workers = [(tools, flags) for m, tools, flags in server.history if m == 'gpt-6-luna']
            assert 'OWNER_TO_SCOUT' not in workers[0][1] and 'OWNER_TO_SCOUT' in workers[1][1]
            assert all('OWNER_TO_SCOUT' not in flags for m, _, flags in server.history if m == 'gpt-6.3-astra')
            assert all('PARENT_PRIVATE' not in flags and 'SHARED_CONTRACT' in flags and 'Locate evidence' in flags
                       and set(tools) == {'read', 'grep', 'ls', 'find', 'caller_ping', 'subagent_done'}
                       for tools, flags in workers)
            assert server.reviews == int(auto)
            print('PASS: isolated owner-to-child and child-to-parent delivery, auto reviews:', server.reviews)
        except Exception:
            for item in panes():
                print(herdr('pane', 'read', item['pane_id'], '--source', 'recent-unwrapped', '--lines', '40', raw=True)[-1700:])
            raise
        finally:
            release.set()
            server.shutdown()
