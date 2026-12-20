"""Launch the pinned bridge's CLI child, never the single-turn benchmark guard."""
import os
import sys

import fable
from native import check_models


def launch(args):
    # Only the SDK's Pi-backed MCP tools, never Claude Code's host tools or
    # settings sources. Keep its session and stdio protocol intact across turns.
    for flag in ('--model=' + fable.MODEL, '--tools=', '--setting-sources='):
        key = flag.split('=')[0]
        if [arg for arg in args if arg.split('=')[0] == key] != [flag]:
            raise ValueError('unexpected bridge arguments')
    if '--strict-mcp-config' not in args or any(arg.startswith('--fallback-model') for arg in args):
        raise ValueError('unexpected bridge policy')
    check_models(['claude-bridge/' + fable.MODEL])
    binary, _ = fable.preflight()
    env = fable.environment()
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
        sys.exit('Fable blocked: check CLI, first-party subscription, provider breaker and bridge policy')
