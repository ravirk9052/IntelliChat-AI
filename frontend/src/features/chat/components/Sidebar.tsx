import { useState, type FormEvent } from "react";
import type { User } from "../../../types/auth";
import type { ChatSession } from "../../../types/chat";

interface SidebarProps {
  sessions: ChatSession[];
  activeSessionId: string | null;
  loadingSessions: boolean;
  isStreaming: boolean;
  isOpenMobile: boolean;
  user: User | null;
  onCloseMobile: () => void;
  onNewChat: () => void;
  onSelectSession: (sessionId: string) => void;
  onRenameSession: (sessionId: string, title: string) => void;
  onDeleteSession: (sessionId: string) => void;
  onLogout: () => void;
}

export function Sidebar({
  sessions,
  activeSessionId,
  loadingSessions,
  isStreaming,
  isOpenMobile,
  user,
  onCloseMobile,
  onNewChat,
  onSelectSession,
  onRenameSession,
  onDeleteSession,
  onLogout,
}: SidebarProps) {
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draftTitle, setDraftTitle] = useState("");

  const startEditing = (session: ChatSession) => {
    setEditingId(session.id);
    setDraftTitle(session.title);
  };

  const commitRename = (e: FormEvent, sessionId: string) => {
    e.preventDefault();
    const trimmed = draftTitle.trim();
    if (trimmed) {
      onRenameSession(sessionId, trimmed);
    }
    setEditingId(null);
  };

  return (
    <>
      {isOpenMobile && (
        <div
          onClick={onCloseMobile}
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
        />
      )}

      <aside
        className={`fixed inset-y-0 left-0 z-40 flex w-72 flex-col border-r border-slate-800 bg-slate-900 transition-transform duration-200 lg:static lg:translate-x-0 ${
          isOpenMobile ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <div className="flex items-center justify-between border-b border-slate-800 px-4 py-3.5">
          <div>
            <p className="text-sm font-bold tracking-tight text-white">
              IntelliChat AI
            </p>
            <p className="text-[11px] text-slate-400">Multi-Session Gemini Chat</p>
          </div>
          <button
            type="button"
            onClick={onCloseMobile}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-800 hover:text-white lg:hidden"
            aria-label="Close sidebar"
          >
            ✕
          </button>
        </div>

        <div className="p-3">
          <button
            type="button"
            disabled={isStreaming}
            onClick={() => {
              onNewChat();
              onCloseMobile();
            }}
            className="flex w-full items-center justify-center gap-2 rounded-xl border border-slate-700 bg-slate-800/80 px-3.5 py-2.5 text-sm font-medium text-white transition hover:border-indigo-500/60 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            <span className="text-base leading-none">+</span>
            <span>New chat</span>
          </button>
        </div>

        <div className="flex-1 overflow-y-auto px-2.5 pb-3">
          <p className="px-2 pb-1.5 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
            Conversations
          </p>

          {loadingSessions && sessions.length === 0 && (
            <p className="px-2 py-3 text-xs text-slate-400">
              Loading conversations...
            </p>
          )}

          {!loadingSessions && sessions.length === 0 && (
            <p className="px-2 py-3 text-xs text-slate-500">
              No conversations yet. Start a new chat above.
            </p>
          )}

          <ul className="space-y-1">
            {sessions.map((session) => {
              const isActive = session.id === activeSessionId;
              const isEditing = editingId === session.id;

              return (
                <li key={session.id}>
                  {isEditing ? (
                    <form
                      onSubmit={(e) => commitRename(e, session.id)}
                      className="flex items-center gap-1.5 rounded-xl bg-slate-800 px-2.5 py-1.5"
                    >
                      <input
                        type="text"
                        value={draftTitle}
                        onChange={(e) => setDraftTitle(e.target.value)}
                        autoFocus
                        onKeyDown={(e) => {
                          if (e.key === "Escape") {
                            setEditingId(null);
                          }
                        }}
                        className="min-w-0 flex-1 rounded bg-slate-950 px-2 py-1 text-xs text-white outline-none ring-1 ring-indigo-500"
                      />
                      <button
                        type="submit"
                        className="rounded px-1.5 py-1 text-[11px] font-medium text-indigo-300 hover:bg-slate-700"
                      >
                        Save
                      </button>
                    </form>
                  ) : (
                    <div
                      className={`group flex items-center justify-between rounded-xl px-2.5 py-2 text-sm transition ${
                        isActive
                          ? "bg-slate-800 text-white"
                          : "text-slate-300 hover:bg-slate-800/50 hover:text-white"
                      }`}
                    >
                      <button
                        type="button"
                        disabled={isStreaming && !isActive}
                        onClick={() => {
                          onSelectSession(session.id);
                          onCloseMobile();
                        }}
                        className="min-w-0 flex-1 text-left disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        <p className="truncate text-xs font-medium">
                          {session.title}
                        </p>
                      </button>

                      <div className="ml-2 flex shrink-0 items-center gap-1 opacity-0 transition group-hover:opacity-100 focus-within:opacity-100">
                        <button
                          type="button"
                          title="Rename chat"
                          onClick={() => startEditing(session)}
                          className="rounded p-1 text-xs text-slate-400 hover:bg-slate-700 hover:text-white"
                        >
                          ✎
                        </button>
                        <button
                          type="button"
                          disabled={isStreaming && isActive}
                          title="Delete chat"
                          onClick={() => onDeleteSession(session.id)}
                          className="rounded p-1 text-xs text-slate-400 hover:bg-rose-950/70 hover:text-rose-300 disabled:opacity-40"
                        >
                          🗑
                        </button>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        </div>

        <div className="border-t border-slate-800 p-3">
          {user && (
            <div className="flex items-center justify-between gap-2 rounded-xl bg-slate-950/70 px-3 py-2.5">
              <div className="min-w-0">
                <p className="truncate text-xs font-semibold text-slate-100">
                  {user.full_name}
                </p>
                <p className="truncate text-[11px] text-slate-400">
                  {user.email}
                </p>
              </div>
              <button
                type="button"
                onClick={onLogout}
                className="shrink-0 rounded-lg border border-slate-700 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:border-rose-500/60 hover:bg-rose-950/40 hover:text-rose-200"
              >
                Sign out
              </button>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
