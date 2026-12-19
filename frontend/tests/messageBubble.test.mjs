import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

let vite;
let MessageBubble;

before(async () => {
  vite = await createServer({
    configFile: "vite.config.ts",
    server: { middlewareMode: true },
    appType: "custom",
  });
  ({ MessageBubble } = await vite.ssrLoadModule(
    "/src/features/chat/components/MessageBubble.tsx"
  ));
});

after(async () => {
  await vite?.close();
});

function renderMessage(props) {
  return renderToStaticMarkup(createElement(MessageBubble, props));
}

test("normal messages with null citations render Markdown and token usage without sources", () => {
  const html = renderMessage({
    role: "assistant",
    content: "A normal **chat** reply.",
    citations: null,
    promptTokens: 12,
    completionTokens: 6,
    tokenCount: 18,
  });

  assert.match(html, /<strong>chat<\/strong>/);
  assert.match(html, /12 in/);
  assert.doesNotMatch(html, />Sources</);
});

test("legacy messages with omitted citations render without a source section", () => {
  const html = renderMessage({ role: "assistant", content: "Older saved reply." });

  assert.match(html, /Older saved reply/);
  assert.doesNotMatch(html, />Sources</);
});

test("RAG messages render each source filename and PDF page", () => {
  const html = renderMessage({
    role: "assistant",
    content: "The launch is in June.",
    citations: [
      { document_id: "doc-1", filename: "roadmap.pdf", page_number: 4 },
    ],
  });

  assert.match(html, />Sources</);
  assert.match(html, /roadmap\.pdf/);
  assert.match(html, /page 4/);
});
