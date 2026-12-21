// Installed alongside pi-better-render's text renderer. Keep the optional
// image, download, terminal interception and provider-context hooks out.
import { copyToClipboard, getMarkdownTheme, type ExtensionAPI } from '@earendil-works/pi-coding-agent';
import { noMath } from './src/core/render/context.ts';
import { clearLexCache } from './src/core/render/lexer.ts';
import { createStyle } from './src/core/style.ts';
import { bumpVersion, state } from './src/core/state.ts';
import { applyPatch, removePatch } from './src/pi/patch.ts';
import { clearBlockCache, RichMarkdown } from './src/pi/rich-markdown.ts';

export default function betterRender(pi: ExtensionAPI) {
  let refresh: (() => void) | undefined;
  pi.on('session_start', (_, ctx) => {
    if (ctx.mode !== 'tui') return;
    // Upstream probes Pi's widget host for fullscreen copy support.
    const key = 'pi-better-render:probe';
    ctx.ui.setWidget(key, tui => {
      let colors: unknown;
      let style: ReturnType<typeof createStyle> | undefined;
      function currentStyle() {
        const theme = ctx.ui.theme;
        if (!style || !colors || colors !== theme.colors) {
          colors = theme.colors;
          style = createStyle(theme, (code, lang) => getMarkdownTheme().highlightCode?.(code, lang));
        }
        return style;
      }
      applyPatch((text, paddingX, streaming, transform) => new RichMarkdown(text, {
        paddingX, streaming, transform, style: currentStyle, math: noMath,
        copyCode: tui.mode === 'fullscreen' ? copyToClipboard : undefined,
        onCopyError: () => ctx.ui.notify('Could not copy code', 'warning'),
        requestRender: () => tui.requestRender(),
      }));
      refresh = () => {
        bumpVersion();
        tui.invalidate();
        tui.requestRender();
      };
      return { render: () => [], invalidate() {} };
    });
    ctx.ui.setWidget(key, undefined);
    refresh?.();
  });
  pi.on('session_shutdown', () => {
    refresh = undefined;
    removePatch();
    clearBlockCache();
    clearLexCache();
  });
  pi.registerCommand('better-render', {
    description: 'Rich assistant Markdown: status | on | off',
    async handler(args, ctx) {
      const mode = args.trim();
      if (!refresh) return ctx.ui.notify('Rich Markdown requires the Pi terminal UI', 'warning');
      if (mode === 'on' || mode === 'off') {
        state.enabled = mode === 'on';
        refresh();
      } else if (mode && mode !== 'status') return ctx.ui.notify('Use /better-render status, on or off', 'warning');
      ctx.ui.notify(`Rich Markdown: ${state.enabled ? 'on' : 'off'}`, 'info');
    },
  });
}
