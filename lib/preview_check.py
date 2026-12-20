"""Real Chromium + Pi RPC and a loopback scripted observer, outside the Nix build sandbox."""
import asyncio
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Thread

from delegation import Probe
from profiles import RUNTIME
import viewport


class Script(Probe):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        server = self.server
        server.history.append(req)
        reply = dict(op='finish', outcome='completed', evidence='Rendered result', friction=[])
        if len(server.history) == 1:
            if server.frontend:
                match = re.search(r'button .Send beacon. [^\n]*?ref=(e\d+)', str(req['messages']))
                reply = dict(op='ref', ref=match[1] if match else 'e0')
            else:
                reply = dict(op='click', x=400, y=240)
        self.respond(req, None, json.dumps(reply))


def check():
    if not RUNTIME.get('preview'):
        raise ValueError('browser checks require the pi-bench-browser package')
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Script) as server:
        root = Path(tmp)
        site = root / 'public'
        site.mkdir()
        (site / 'index.html').write_text('''<!doctype html><title>Station</title>
<!-- HIDDEN_SOURCE_MARKER -->
<button style="position:absolute;left:300px;top:210px;width:200px;height:60px"
 onclick="this.textContent='Beacon sent'">Send beacon</button>''')
        agent = root / 'agent'
        agent.mkdir()
        (agent / 'AGENTS.md').write_text('PRIVATE_GLOBAL_MARKER')
        (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
            'api': 'openai-completions', 'apiKey': 'offline', 'baseUrl': f'http://127.0.0.1:{server.server_port}/v1',
            'models': [{'id': 'observer', 'input': ['text', 'image']}],
        }}}))
        env = dict(HOME=tmp, PATH=RUNTIME['tools'], PI_OFFLINE='1', PI_CODING_AGENT_DIR=str(agent))
        Thread(target=server.serve_forever, daemon=True).start()
        try:
            for mode in ('verify', 'inspect-ui'):
                profile = dict(viewport.observer(mode), model='fixture/observer', effort='off')
                job = root / mode
                job.mkdir()
                server.history, server.frontend = [], mode == 'inspect-ui'
                report = asyncio.run(viewport.run(profile, site, 'Signal the station.', job, job, env))
                messages = str([r['messages'] for r in server.history])
                if (report['calls'] != 2 or len(server.history) != 2 or any(r.get('tools') for r in server.history)
                        or 'HIDDEN_SOURCE_MARKER' in messages or 'PRIVATE_GLOBAL_MARKER' in messages
                        or str(site) in messages or ('Send beacon' in messages) != server.frontend
                        or ('Beacon sent' in messages) != server.frontend
                        or (job / '00.png').read_bytes() == (job / '01.png').read_bytes()):
                    raise RuntimeError('preview frame, tool or observer context mismatch')
                for count, req in enumerate(server.history, 1):
                    images = [p for msg in req['messages'] if isinstance(msg['content'], list)
                              for p in msg['content'] if p['type'] == 'image_url']
                    if len(images) != count:
                        raise RuntimeError('missing image in provider request')
        finally:
            server.shutdown()
    return 'Browser: real Chromium, both MCP surfaces, Pi RPC, scripted clicks, frame change and no hidden context passed'
