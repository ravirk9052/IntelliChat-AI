import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

interface ChatComposerProps {
  isStreaming: boolean;
  hasDocuments?: boolean;
  useDocuments?: boolean;
  onUseDocumentsChange?: (enabled: boolean) => void;
  disabled?: boolean;
  draftOverride?: string;
  onDraftOverrideApplied?: () => void;
  onSend: (message: string) => void;
  onStop: () => void;
}

export function ChatComposer({
  isStreaming,
  hasDocuments = false,
  useDocuments = false,
  onUseDocumentsChange,
  disabled = false,
  draftOverride,
  onDraftOverrideApplied,
  onSend,
  onStop,
}: ChatComposerProps) {
  const [text, setText] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (draftOverride) {
      setText(draftOverride);
      onDraftOverrideApplied?.();
      textareaRef.current?.focus();
    }
  }, [draftOverride, onDraftOverrideApplied]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 180)}px`;
  }, [text]);

  const submitMessage = () => {
    const trimmed = text.trim();
    if (!trimmed || isStreaming || disabled) {
      return;
    }
    onSend(trimmed);
    setText("");
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    submitMessage();
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submitMessage();
    }
  };

  return (
    <div className="border-t border-slate-800 bg-slate-950/90 px-4 py-3.5 sm:px-6">
      <label className="mx-auto mb-2 flex max-w-3xl items-center gap-2 text-xs text-slate-400">
        <input type="checkbox" checked={useDocuments} disabled={!hasDocuments || isStreaming}
          onChange={(event) => onUseDocumentsChange?.(event.target.checked)}
          className="rounded border-slate-700 bg-slate-900 text-indigo-500 focus:ring-indigo-500" />
        Use this chat’s PDFs as context
        {!hasDocuments && <span className="text-slate-600">(upload a PDF above)</span>}
      </label>
      <form
        onSubmit={handleSubmit}
        className="mx-auto flex max-w-3xl items-end gap-2.5 rounded-2xl border border-slate-800 bg-slate-900/90 p-2.5 shadow-lg focus-within:border-indigo-500/60"
      >
        <textarea
          ref={textareaRef}
          rows={1}
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={handleKeyDown}
          disabled={disabled}
          placeholder="Message IntelliChat AI... (Enter to send, Shift+Enter for new line)"
          className="max-h-44 min-h-[40px] flex-1 resize-none bg-transparent px-2 py-2 text-sm text-slate-100 placeholder-slate-500 outline-none disabled:opacity-50"
        />

        {isStreaming ? (
          <button
            type="button"
            onClick={onStop}
            className="shrink-0 rounded-xl bg-rose-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-rose-500"
          >
            Stop generating
          </button>
        ) : (
          <button
            type="submit"
            disabled={!text.trim() || disabled}
            className="shrink-0 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Send
          </button>
        )}
      </form>
    </div>
  );
}
