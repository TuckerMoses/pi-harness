import type { ExtensionAPI } from "@earendil-works/pi-coding-agent";

export default function lowVerbosity(pi: ExtensionAPI) {
  pi.on("before_agent_start", ({ systemPromptOptions }) => {
    systemPromptOptions.sections.reply_style =
      "Default to brief, direct replies. Lead with the answer. Skip recaps and routine narration. " +
      "Keep essential caveats and provide full detail when requested.";
  });

  pi.on("before_provider_request", ({ payload }, { model }) => {
    if (model?.provider !== "openai" || !/^gpt-[56](?:[.-]|$)/.test(model.id)) return;
    if (model.api !== "openai-responses" && model.api !== "openai-codex-responses") return;
    if (!payload || typeof payload !== "object" || !("input" in payload)) return;
    const text = "text" in payload ? payload.text : undefined;
    if (text != null && typeof text !== "object") return;
    return { ...payload, text: { ...text, verbosity: "low" } };
  });
}
