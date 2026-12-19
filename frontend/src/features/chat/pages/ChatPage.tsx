import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useAppDispatch, useAppSelector } from "../../../app/hooks";
import { AlertBanner } from "../../../components/ui/AlertBanner";
import { logoutUser } from "../../auth/authSlice";
import {
  abortActiveStream,
  clearChatError,
  createNewSession,
  loadSessions,
  removeSession,
  renameSession,
  selectSession,
  sendChatMessage,
} from "../chatSlice";
import { ChatComposer } from "../components/ChatComposer";
import { MessageList } from "../components/MessageList";
import { Sidebar } from "../components/Sidebar";
import { DocumentPanel } from "../components/DocumentPanel";

export function ChatPage() {
  const dispatch = useAppDispatch();
  const { user } = useAppSelector((state) => state.auth);
  const {
    sessions,
    activeSessionId,
    messagesBySession,
    streamingSessionId,
    streamingContent,
    streamingSources,
    loadingSessions,
    loadingMessages,
    error,
  } = useAppSelector((state) => state.chat);

  const [mobileSidebarOpen, setMobileSidebarOpen] = useState(false);
  const [starterDraft, setStarterDraft] = useState<string | undefined>(undefined);
  const [hasDocuments, setHasDocuments] = useState(false);
  const [useDocuments, setUseDocuments] = useState(false);

  useEffect(() => {
    void dispatch(loadSessions());
  }, [dispatch]);

  useEffect(() => {
    setHasDocuments(false);
    setUseDocuments(false);
  }, [activeSessionId]);

  useEffect(() => {
    if (
      activeSessionId &&
      !messagesBySession[activeSessionId] &&
      streamingSessionId !== activeSessionId
    ) {
      void dispatch(selectSession(activeSessionId));
    }
  }, [activeSessionId, messagesBySession, streamingSessionId, dispatch]);

  const activeSession =
    sessions.find((session) => session.id === activeSessionId) ?? null;
  const activeMessages = activeSessionId
    ? messagesBySession[activeSessionId] ?? []
    : [];
  const isStreaming = Boolean(streamingSessionId);

  const handleNewChat = () => {
    if (isStreaming) return;
    void dispatch(createNewSession(undefined));
  };

  const handleSend = (message: string) => {
    void dispatch(
      sendChatMessage({
        sessionId: activeSessionId,
        message,
        useDocuments,
      })
    );
  };

  return (
    <div className="flex h-screen overflow-hidden bg-slate-950 text-slate-100">
      <Sidebar
        sessions={sessions}
        activeSessionId={activeSessionId}
        loadingSessions={loadingSessions}
        isStreaming={isStreaming}
        isOpenMobile={mobileSidebarOpen}
        user={user}
        onCloseMobile={() => setMobileSidebarOpen(false)}
        onNewChat={handleNewChat}
        onSelectSession={(sessionId) => void dispatch(selectSession(sessionId))}
        onRenameSession={(sessionId, title) =>
          void dispatch(renameSession({ sessionId, title }))
        }
        onDeleteSession={(sessionId) => {
          if (streamingSessionId === sessionId) {
            abortActiveStream();
          }
          void dispatch(removeSession(sessionId));
        }}
        onLogout={() => {
          abortActiveStream();
          void dispatch(logoutUser());
        }}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center justify-between gap-3 border-b border-slate-800 bg-slate-950/90 px-4 py-3 sm:px-6">
          <div className="flex min-w-0 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileSidebarOpen(true)}
              className="rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-800 lg:hidden"
              aria-label="Open conversations"
            >
              ☰
            </button>
            <h1 className="truncate text-sm font-semibold text-white">
              {activeSession ? activeSession.title : "New Chat"}
            </h1>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            <Link to="/analytics" className="rounded-lg border border-slate-800 bg-slate-900 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-slate-800">Analytics</Link>
            {activeSession?.has_summary && (
              <span
                title="Older messages compressed into rolling session memory"
                className="hidden rounded-full border border-indigo-500/30 bg-indigo-950/50 px-2.5 py-1 text-[11px] font-medium text-indigo-300 sm:inline-block"
              >
                Memory Active
              </span>
            )}
            {(activeSession?.total_tokens ?? 0) > 0 && (
              <span className="hidden rounded-full border border-slate-800 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-400 sm:inline-block">
                {activeSession!.total_tokens!.toLocaleString()} tokens
              </span>
            )}
            <span className="rounded-full border border-slate-800 bg-slate-900 px-3 py-1 text-[11px] font-medium text-slate-300">
              {isStreaming ? "Streaming..." : "AI Ready"}
            </span>
          </div>
        </header>

        <DocumentPanel sessionId={activeSessionId} onDocumentsChanged={(available) => {
          setHasDocuments(available);
          if (!available) setUseDocuments(false);
        }} />

        {error && (
          <div className="mx-auto w-full max-w-3xl px-4 pt-3 sm:px-6">
            <div className="flex items-start justify-between gap-2">
              <div className="flex-1">
                <AlertBanner message={error} />
              </div>
              <button
                type="button"
                onClick={() => dispatch(clearChatError())}
                className="rounded-lg px-2 py-1 text-xs text-slate-400 hover:bg-slate-800 hover:text-white"
              >
                Dismiss
              </button>
            </div>
          </div>
        )}

        <MessageList
          messages={activeMessages}
          streamingContent={streamingContent}
          streamingSources={streamingSources}
          isStreaming={isStreaming && streamingSessionId === activeSessionId}
          loadingMessages={loadingMessages}
          onSelectPrompt={(prompt) => setStarterDraft(prompt)}
        />

        <ChatComposer
          isStreaming={isStreaming}
          hasDocuments={hasDocuments}
          useDocuments={useDocuments}
          onUseDocumentsChange={setUseDocuments}
          draftOverride={starterDraft}
          onDraftOverrideApplied={() => setStarterDraft(undefined)}
          onSend={handleSend}
          onStop={abortActiveStream}
        />
      </div>
    </div>
  );
}
