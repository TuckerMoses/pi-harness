
// Appended to Maestro's adapters/pi/session.js, which returns a worker's newest text as its
// result. A worker often adds a closing line after the host asks "Is your task complete?" or
// around its subagent_done call, and that line used to replace the report. Keep a longer
// answer given just before, followed by the closing line. Never look past a real message.
function keepReport(entries, index) {
    const text = ({ content }) => typeof content === "string" ? content
        : content.flatMap((block) => block.type === "text" ? [block.text] : []).join("\n").trim();
    const newest = entries[index].message;
    const parts = [text(newest)];
    let closing = finishes(newest);
    for (let i = index - 1; i >= 0; i--) {
        if (entries[i].type !== "message") continue;
        const { message } = entries[i];
        if (message.role === "user") {
            if (!text(message).startsWith("Is your task complete? If it is, call subagent_done now")) break;
            closing = true;
        } else if (message.role === "assistant") {
            closing ||= finishes(message);
            const earlier = text(message);
            if (!earlier) continue;
            if (!closing) break;
            // A shorter one is narration, or a report the worker has since repeated.
            if (earlier.length > parts.join("\n\n").length) parts.unshift(earlier);
            closing = finishes(message);
        }
    }
    return parts.join("\n\n");
}
const finishes = ({ content }) => Array.isArray(content) &&
    content.some((block) => block.type === "toolCall" && block.name === "subagent_done");
// Pi asks the model once more after subagent_done. If that request fails, for example at a
// usage limit, neither the error nor half an answer is the result.
function reported(entries, index) {
    const before = entries.slice(0, index).findLast((e) => e.type === "message" && e.message.role !== "toolResult");
    return !!before && finishes(before.message);
}
