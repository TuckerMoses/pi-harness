"""Launch the pinned bridge's CLI child, never the single-turn benchmark guard."""
import os
import sys

from access import environment, preflight
from native import check_models
from profiles import PROFILES

CLAUDE = {v.split('/')[1]: v for v in PROFILES['models'].values() if v.startswith('claude-bridge/')}


def launch(args):
    # Only the SDK's Pi-backed MCP tools, never Claude Code's host tools or
    # settings sources. Keep its session and stdio protocol intact across turns.
    [model] = [arg.removeprefix('--model=') for arg in args if arg.startswith('--model=')]
    if model not in CLAUDE:
        raise ValueError('unexpected bridge model')
    for flag in ('--model=' + model, '--tools=', '--setting-sources='):
        key = flag.split('=')[0]
        if [arg for arg in args if arg.split('=')[0] == key] != [flag]:
            raise ValueError('unexpected bridge arguments')
    if '--strict-mcp-config' not in args or any(arg.startswith('--fallback-model') for arg in args):
        raise ValueError('unexpected bridge policy')
    check_models([CLAUDE[model]])
    binary, version = preflight()
    if model.endswith('-5-6') and tuple(map(int, version.split('.'))) < (2, 1, 354):
        raise ValueError('Claude Code 2.1.354 or later required')
    env = environment()
    # The bridge forks and resumes from this child's transcript after an interrupt.
    del env['CLAUDE_CODE_SKIP_PROMPT_HISTORY']
    for key in ('CLAUDE_CODE_ELEGANT_MEADOW', 'CLAUDE_CODE_RESUME_INTERRUPTED_TURN_MAX_AGE_MS',
                'CLAUDE_CODE_SILENT_TURN_REMINDER', 'CLAUDE_CODE_TOTAL_TOKENS_REMINDER',
                'CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH'):
        if key in os.environ:
            env[key] = os.environ[key]
    os.execve(binary, [str(binary), *args, '--no-chrome'], env)


if __name__ == '__main__':
    try:
        launch(sys.argv[1:])
    except Exception:
        # No subprocess diagnostics: the arguments can contain prompts or session IDs.
        sys.exit('Claude blocked: check CLI, first-party subscription, provider breaker and bridge policy')
