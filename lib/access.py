"""Local file access, subscription preflight and provider breakers. No trial runner."""
import json
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


def read_regular(path, limit):
    """Bound the actual read and reject links or special files at the final component."""
    error = 'missing or invalid file: ' + path.name
    if path.is_symlink() or not path.is_file():
        raise ValueError(error)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as src:
        if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
            raise ValueError(error)
        data = src.read(limit + 1)
    if len(data) > limit:
        raise ValueError(error)
    return data


def state():
    root = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local/state')) / 'pi-harness'
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def check_breaker(db, model):
    for key, raw, metrics in db.execute("SELECT id,spec,metrics FROM trials WHERE status IN ('running','interrupted')"):
        failed = json.loads(raw)['profile']['model']
        if failed.split('/')[0] != model.split('/')[0]:
            continue
        failure = (json.loads(metrics) if metrics else {}).get('failure')
        if failed != model and failure == 'unsupported_model':
            continue
        raise RuntimeError(f'blocked by {key}: {failure or "unresolved request"}; review before continuing')


def clean_env():
    from profiles import RUNTIME
    return dict(HOME=str(Path.home()), PATH=RUNTIME['tools'], PI_OFFLINE='1', LANG='C.UTF-8')


def environment():
    return {**clean_env(), 'CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC': '1',
            'CLAUDE_CODE_SKIP_PROMPT_HISTORY': '1', 'DISABLE_AUTOUPDATER': '1',
            'CLAUDE_CODE_DISABLE_AUTO_MEMORY': '1', 'ENABLE_CLAUDEAI_MCP_SERVERS': '0',
            'DISABLE_AUTO_COMPACT': '1', 'CLAUDE_CODE_MAX_RETRIES': '0'}


def account(status):
    if not (status.get('loggedIn') is True and status.get('authMethod') == 'claude.ai'
            and status.get('apiProvider') == 'firstParty' and status.get('subscriptionType') in ('max', 'ultra')
            and not status.get('apiKeySource')):
        raise ValueError('requires a first-party Claude.ai Max/Ultra login without API keys')


def preflight():
    binary = Path.home() / '.local/bin/claude'
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError('expected a local Claude Code executable')
    binary = binary.resolve()
    with TemporaryDirectory() as tmp:
        def query(*args):
            proc = subprocess.run([binary, *args], env=environment(), cwd=tmp, capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=20)
            if proc.returncode:
                raise ValueError('Claude CLI preflight failed')
            return proc.stdout
        version = query('--version').decode().split()[0]
        if not re.fullmatch(r'\d+\.\d+\.\d+', version) or tuple(map(int, version.split('.'))) < (2, 1, 321):
            raise ValueError('Fable 5.2 requires Claude Code 2.1.321 or later')
        account(json.loads(query('auth', 'status', '--json')))
    return binary, version
