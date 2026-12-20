"""Exercise a real Pi parent, extension and child against a scripted loopback endpoint.
No remote inference, auth, or host agent directory. Never use this as a quality score.
"""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread

from profiles import command, resolve


def launch(tools, agent, task):
    if 'subagent' in tools:
        return 'subagent', {'agent': agent, 'task': task, 'async': False}
    if 'Agent' in tools:
        return 'Agent', {'subagent_type': agent, 'description': 'Inspect fixture',
                         'prompt': task, 'run_in_background': False}
    raise RuntimeError('missing delegation tool')


class Probe(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        messages = req['messages']
        tools = {t['function']['name'] for t in req.get('tools', [])}
        child = req['model'] == 'worker'
        server = self.server
        server.history.append((req['model'], sorted(tools)))
        call = None
        text = 'done'
        if len(server.history) > 8:
            self.send_error(400)
            return
        if req['model'] == 'observer':
            if tools or any(s in str(messages) for s in ('PARENT_PRIVATE', 'IMPLEMENTATION_PRIVATE', 'PROJECT_PRIVATE')):
                server.errors.append('observer got tools or implementation context: ' + str(tools))
            text = 'OBSERVER_OK'
            server.read_ok = True
        elif req['model'] == 'designer':
            if 'OBSERVER_OK' in str(messages):
                text = 'CHILD_OK'
            elif not tools.intersection({'Agent', 'subagent'}):
                server.errors.append('no nested delegation capability')
            elif not server.negative:
                server.negative = True
                call = launch(tools, 'probe', 'Do not run this unrelated worker')
            else:
                if server.requested:
                    server.errors.append('observer start failed: ' + str(messages[-1])[:350])
                else:
                    server.requested = True
                    call = launch(tools, 'user', 'Try the visible workflow')
        elif child:
            if server.nested:
                server.errors.append('unrelated worker started')
            if 'PARENT_PRIVATE' in str(messages) or 'WORKER_ROLE' not in str(messages):
                server.errors.append('child context mismatch')
            if tools != {'read'}:
                server.errors.append('wrong worker tools: ' + str(sorted(tools)))
            if 'READ_OK' in str(messages):
                text = 'CHILD_OK'
                server.read_ok = True
            else:
                call = 'read', {'path': 'fixture.txt'}
        elif 'CHILD_OK' in str(messages):
            server.received = True
        elif 'subagents_enable' in tools and 'subagent' not in tools:
            call = 'subagents_enable', {}
        elif 'subagent' in tools or 'Agent' in tools:
            if server.nested:
                call = launch(tools, 'frontend', 'IMPLEMENTATION_PRIVATE')
            else:
                call = launch(tools, 'probe', 'Inspect fixture.txt')
        else:
            server.errors.append('no delegation tool')
        self.respond(req, call, text)

    def respond(self, req, call, text):
        server = self.server
        delta = {'role': 'assistant'}
        if call:
            name, args = call
            delta['tool_calls'] = [{'index': 0, 'id': 'call_' + str(len(server.history)),
                                    'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}]
        else:
            delta['content'] = text
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.end_headers()
        for chunk, end in [(delta, None), ({}, 'tool_calls' if call else 'stop')]:
            event = {'id': 'fixture', 'model': req['model'], 'object': 'chat.completion.chunk',
                     'choices': [{'index': 0, 'delta': chunk, 'finish_reason': end}]}
            self.wfile.write(f'data: {json.dumps(event)}\n\n'.encode())
        self.wfile.write(b'data: [DONE]\n\n')


def run(package, nested=False):
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Probe) as server:
        agent = Path(tmp, '.pi/agent')
        (agent / 'agents').mkdir(parents=True)
        if package == 'nicobailon':
            config = agent / 'extensions/subagent/config.json'
            config.parent.mkdir(parents=True)
            config.write_text(json.dumps({'intercomBridge': {'mode': 'off'}}))
            scope = 'extensions: []\nskills: []\ninheritSkills: false\ninheritProjectContext: false'
        else:
            scope = 'extensions: false\nskills: false\ninherit_context: false'
        (agent / 'agents/probe.md').write_text(f'''---
name: probe
description: Inspect the fixture only
model: fixture/worker
tools: read
thinking: off
{scope}
---
WORKER_ROLE. Read the requested file and report its marker.
''')
        if package == 'nicobailon':
            parent = 'tools: read, subagent\nallowedAgents: user'
        else:
            parent = 'tools: read\nallowed_subagents: user'
        observer = 'tools:' if package == 'nicobailon' else 'tools: none'
        for name, model, rules in [('frontend', 'designer', parent), ('user', 'observer', observer)]:
            (agent / f'agents/{name}.md').write_text(
                f'---\nname: {name}\ndescription: isolated {name}\nmodel: fixture/{model}\n'
                f'thinking: off\n{scope}\n{rules}\n---\n{name.upper()}_ROLE. Follow the assigned task.')
        (agent / 'models.json').write_text(json.dumps({'providers': {'fixture': {
            'api': 'openai-completions', 'apiKey': 'offline-fixture',
            'baseUrl': 'http://127.0.0.1:%d/v1' % server.server_port,
            'models': [{'id': name} for name in ('parent', 'worker', 'designer', 'observer')]}}}))
        (agent / 'settings.json').write_text(json.dumps({'retry': {'enabled': False}, 'cacheWarming': 'off'}))
        work = Path(tmp, 'work')
        work.mkdir()
        (work / 'fixture.txt').write_text('READ_OK')
        (work / 'AGENTS.md').write_text('PROJECT_PRIVATE')
        server.nested, server.negative, server.requested = nested, False, False
        server.history, server.errors = [], []
        server.read_ok = server.received = False
        Thread(target=server.serve_forever, daemon=True).start()
        cmd = command(resolve('lead', 'fixture/parent', [package], 'off'))
        env = dict(HOME=tmp, PI_OFFLINE='1', PATH=os.environ['PATH'], PI_CODING_AGENT_DIR=str(agent))
        try:
            proc = subprocess.run([*cmd, '--mode', 'json', '--no-session', 'PARENT_PRIVATE'], cwd=work,
                                  env=env, capture_output=True, timeout=40, stdin=subprocess.DEVNULL)
        finally:
            server.shutdown()
        if nested and (not server.negative or sum(model == 'observer' for model, _ in server.history) != 1):
            server.errors.append('expected one isolated observer after denied sibling')
        if proc.returncode or server.errors or not server.read_ok or not server.received:
            details = []
            for row in proc.stdout.split(b'\n'):
                if not row:
                    continue
                event = json.loads(row)
                if event['type'] == 'tool_execution_end':
                    details.append(str(event['result'].get('content'))[:350])
                elif event['type'] == 'turn_end' and 'errorMessage' in event['message']:
                    details.append(event['message']['errorMessage'][:250])
            raise RuntimeError((package, server.history[:4], server.errors[:2], details[:2], proc.stderr[:500]))
        checks = 'restricted nesting, fresh tool-free observer' if nested else 'worker model, read-only tool list'
        return f'{package}: {len(server.history)} scripted requests, {checks}, result delivered'
