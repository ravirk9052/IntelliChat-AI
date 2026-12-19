import { MarkdownContent } from "./MarkdownContent";
import type { SourceCitation } from "../../../types/chat";

interface MessageBubbleProps {
  role: "user" | "assistant" | "system";
  content: string;
  isStreaming?: boolean;
  promptTokens?: number | null;
  completionTokens?: number | null;
  tokenCount?: number | null;
  citations?: SourceCitation[] | null;
}

export function MessageBubble({
  role,
  content,
  isStreaming = false,
  promptTokens,
  completionTokens,
  tokenCount,
  citations = [],
}: MessageBubbleProps) {
  if (role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-indigo-600 px-4 py-2.5 text-sm leading-relaxed text-white shadow-sm sm:max-w-[75%]">
          <p className="whitespace-pre-wrap break-words">{content}</p>
        </div>
      </div>
    );
  }

  const hasTokenInfo =
    !isStreaming &&
    (tokenCount != null || promptTokens != null || completionTokens != null);
  // API responses from ordinary and legacy messages may contain SQL NULL here.
  // Normalize the wire value once before rendering the optional citations section.
  const visibleCitations = Array.isArray(citations)
    ? citations.filter(
        (citation): citation is SourceCitation =>
          Boolean(citation) &&
          typeof citation.document_id === "string" &&
          typeof citation.filename === "string" &&
          typeof citation.page_number === "number"
      )
    : [];

  return (
    <div className="flex items-start gap-3">
      <div
        aria-hidden="true"
        className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-indigo-500/40 bg-indigo-950/70 text-xs font-bold text-indigo-300"
      >
        AI
      </div>

      <div className="min-w-0 flex-1 rounded-2xl border border-slate-800 bg-slate-900/75 px-4 py-3">
        {content ? (
          <MarkdownContent content={content} />
        ) : (
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <span className="h-2 w-2 animate-pulse rounded-full bg-indigo-400" />
            <span>Thinking...</span>
          </div>
        )}

        {isStreaming && content && (
          <span
            aria-hidden="true"
            className="mt-1 inline-block h-4 w-1.5 animate-pulse rounded-sm bg-indigo-400 align-middle"
          />
        )}

        {hasTokenInfo && (
          <div className="mt-2 flex items-center justify-end gap-2 text-[11px] text-slate-500">
            {promptTokens != null && completionTokens != null ? (
              <span>
                {promptTokens} in · {completionTokens} out
                {tokenCount != null ? ` · ${tokenCount} total` : ""}
              </span>
            ) : (
              tokenCount != null && <span>{tokenCount} tokens</span>
            )}
          </div>
        )}
        {visibleCitations.length > 0 && (
          <div className="mt-3 border-t border-slate-800 pt-2">
            <p className="mb-1 text-[10px] font-semibold uppercase tracking-wide text-indigo-300">Sources</p>
            <ul className="flex flex-wrap gap-1.5">
              {visibleCitations.map((citation) => (
                <li key={`${citation.document_id}-${citation.page_number}`} className="rounded-md border border-indigo-500/25 bg-indigo-950/40 px-2 py-1 text-[11px] text-indigo-200">
                  {citation.filename} · page {citation.page_number}
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  );
}
