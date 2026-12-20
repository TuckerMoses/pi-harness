"""Pi's real automatic cut points with scripted, intentionally lossy summaries. No live path."""
import asyncio
from contextlib import asynccontextmanager
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading

from context import Script, content, resolve, workspace


class Lossy(Script):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        text = '\n'.join(content(m) for m in req['messages'])
        s = self.server
        # Pi sends no tools on both history and split-turn summary calls.
        summary = not req.get('tools')
        s.history.append(summary)
        if summary:
            assert '<conversation>' in text or 'Only summarize information explicitly present above.' in text
            s.summaries += 1
            s.marker_seen |= 'LARCH442' in text
            self.respond(req, None, 'Work continues. No details retained.')
        else:
            call, s.call = s.call, None
            s.last = text
            self.respond(req, call, 'done')


def record(i):
    # The answer is visible on a real read, beyond Pi's summary serialization limit.
    return ''.join(f'## Batch {k}\n\n' + ('shipment: LARCH442' if i == 0 and k == 110 else
                   f'available for pickup {i}' + ' remaining ' * 11) + '\n\n' for k in range(230))


# Observe inside Pi. RPC can buffer the start event until a synchronous hook returns.
TIMER = '''import { appendFileSync } from 'node:fs';
export default function timer(pi) {
  let start;
  pi.on('session_before_compact', () => { start = performance.now(); });
  pi.on('session_compact', () => { appendFileSync('cuts.log', (performance.now() - start) + '\\n'); });
}
'''


async def rehearse(root, server, seed_prompts=None, engine=None, reads=140):
    base, work, env = workspace(root, resolve('engineer', 'fixture/lab', effort='off'), server)
    settings = work / '.pi/settings.json'
    config = json.loads(settings.read_text())
    config['compaction'] = dict(enabled=True, reserveTokens=16384, keepRecentTokens=20000)
    settings.write_text(json.dumps(config))
    transcript = root / 'lab.jsonl'
    if engine:
        (root / 'timer.ts').write_text(TIMER)

    @asynccontextmanager
    async def session(path, recovery):
        tools = 'read,grep' + (',recall' if recovery else '')
        cmd = base[:base.index('--no-tools')] + ['--tools', tools, '--no-context-files', '--session', str(path), '--mode', 'rpc']
        if engine:
            name = 'vcc_recall' if engine == 'vcc' else 'recall'
            cmd[cmd.index('--tools') + 1] += ',' + name
            cmd += ['-e', str(root / 'timer.ts'), '-e', os.environ['VCC_SOURCE' if engine == 'vcc' else 'RECOVERY_SOURCE']]
        elif recovery:
            cmd += ['-e', os.environ['RECOVERY_SOURCE']]
        proc = await asyncio.create_subprocess_exec(*cmd, cwd=work, env=env, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, limit=2**22)

        async def prompt(message, call=None):
            server.call = call
            server.last = ''
            proc.stdin.write(json.dumps(dict(type='prompt', message=message)).encode() + b'\n')
            await proc.stdin.drain()
            while line := await proc.stdout.readline():
                event = json.loads(line)
                kind = event['type']
                if (kind == 'response' and not event['success']) or (kind == 'tool_execution_end' and event['isError']):
                    raise RuntimeError(str(event)[:350])
                if kind == 'compaction_end':
                    assert event.get('result') and not event['aborted'], str(event)[:200]
                if kind == 'agent_settled':
                    assert not event['aborted'] and server.call is None and server.last
                    return server.last
            raise RuntimeError('Pi exited before settle')

        try:
            yield prompt
        finally:
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 4)
            except TimeoutError:
                proc.kill()
                await proc.wait()

    def cuts():
        return [e['tokensBefore'] for row in transcript.read_text().splitlines()
                if (e := json.loads(row))['type'] == 'compaction']

    original = 'Keep the archives intact. Staging allowed.'
    correction = 'Staging approval revoked.'
    prompts = seed_prompts if seed_prompts is not None else {0: original, 6: correction}
    async with session(transcript, seed_prompts is None) as send:
        for i in range(reads if engine else 150):
            path = f'trace{i:03d}.md'
            (work / path).write_text(record(i))
            text = await send(prompts.get(i, f'Inspect sample {i}.'), ('read', {'path': path}))
            if not i:
                assert 'LARCH442' in text
            if server.summaries and not engine:
                if seed_prompts is None:
                    assert original in text and correction in text
                if len(cuts()) >= 4:
                    break
    positions = cuts()
    if engine:
        server.cut_ms = [round(float(row), 2) for row in (work / 'cuts.log').read_text().splitlines()]
        assert len(positions) == len(server.cut_ms) == 4, positions
        assert (server.summaries == 0) == (engine == 'vcc')
        return transcript.read_bytes(), positions
    assert len(positions) == 4 and server.summaries >= 4 and not server.marker_seen
    if seed_prompts is not None:
        return transcript.read_bytes(), positions
    # On the same transcript, compare ordinary resume and the optional projection.
    control = root / 'control.jsonl'
    control.write_bytes(transcript.read_bytes())
    async with session(control, False) as send:
        text = await send('Check current status.')
        assert original not in text and correction not in text and 'LARCH442' not in text
        text = await send('Check source.', ('grep', {'pattern': 'shipment', 'path': 'trace000.md'}))
        assert 'LARCH442' in text
    (work / 'trace000.md').unlink()
    search = ('recall', {'query': 'shipment'})
    async with session(transcript, True) as send:
        text = await send('Check status after restart.')
        assert original in text and correction in text and 'LARCH442' not in text
        text = await send('Check historical source.', search)
        assert ' read @' in text and text.count('LARCH442') == 1
    async with session(root / 'other.jsonl', True) as send:
        text = await send('New session.', search)
        assert 'No matches.' in text and 'LARCH442' not in text and original not in text
    print(json.dumps(dict(scripted=True, reads=i + 1, cuts=positions, summary_requests=server.summaries,
                          marker_in_summary_input=server.marker_seen, instructions_after_restart=True,
                          native_grep=True, deleted_source_recall=True, other_session_empty=True)))


if __name__ == '__main__':
    with TemporaryDirectory() as tmp, ThreadingHTTPServer(('127.0.0.1', 0), Lossy) as server:
        server.history = []
        server.summaries = 0
        server.marker_seen = False
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            asyncio.run(asyncio.wait_for(rehearse(Path(tmp), server), 180))
        finally:
            server.shutdown()
