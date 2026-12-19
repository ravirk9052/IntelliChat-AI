import { useEffect, useRef } from "react";
import type { ChatMessage, SourceCitation } from "../../../types/chat";
import { MessageBubble } from "./MessageBubble";

interface MessageListProps {
  messages: ChatMessage[];
  streamingContent: string;
  streamingSources: SourceCitation[];
  isStreaming: boolean;
  loadingMessages: boolean;
  onSelectPrompt: (prompt: string) => void;
}

const STARTER_PROMPTS = [
  "Explain how Server-Sent Events (SSE) work with an example in Python.",
  "Compare PostgreSQL relational storage with ChromaDB vector search.",
  "Write a clean TypeScript React custom hook with proper error handling.",
];

export function MessageList({
  messages,
  streamingContent,
  streamingSources,
  isStreaming,
  loadingMessages,
  onSelectPrompt,
}: MessageListProps) {
  const bottomRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, streamingContent, isStreaming]);

  if (loadingMessages && messages.length === 0) {
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <div className="flex items-center gap-3 text-sm text-slate-400">
          <span className="h-4 w-4 animate-spin rounded-full border-2 border-indigo-500/30 border-t-indigo-400" />
          <span>Loading conversation...</span>
        </div>
      </div>
    );
  }

  if (messages.length === 0 && !isStreaming) {
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <div className="w-full max-w-2xl text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl border border-indigo-500/30 bg-indigo-950/60 text-base font-bold text-indigo-300">
            AI
          </div>
          <h2 className="mt-4 text-xl font-semibold text-white">
            How can I help you today?
          </h2>
          <p className="mt-1.5 text-sm text-slate-400">
            Start a conversation below or pick an example prompt. Your history is saved
            automatically per session.
          </p>

          <div className="mt-6 grid gap-2.5 sm:grid-cols-3">
            {STARTER_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                onClick={() => onSelectPrompt(prompt)}
                className="rounded-xl border border-slate-800 bg-slate-900/70 p-3.5 text-left text-xs leading-relaxed text-slate-300 transition hover:border-indigo-500/50 hover:bg-slate-800/80 hover:text-white"
              >
                {prompt}
              </button>
            ))}
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6">
      <div className="mx-auto max-w-3xl space-y-5">
        {messages.map((msg) => (
          <MessageBubble
            key={msg.id}
            role={msg.role}
            content={msg.content}
            promptTokens={msg.prompt_tokens}
            completionTokens={msg.completion_tokens}
            tokenCount={msg.token_count}
            citations={msg.citations}
          />
        ))}

        {isStreaming && (
          <MessageBubble
            role="assistant"
            content={streamingContent}
            citations={streamingSources}
            isStreaming
          />
        )}

        <div ref={bottomRef} />
      </div>
    </div>
  );
}
