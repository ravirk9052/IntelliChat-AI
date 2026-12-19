import { createAsyncThunk, createSlice, PayloadAction } from "@reduxjs/toolkit";
import type { ChatMessage, ChatSession } from "../../types/chat";
import { logoutUser } from "../auth/authSlice";
import {
  createSessionApi,
  deleteSessionApi,
  fetchSessionDetailApi,
  fetchSessionsApi,
  renameSessionApi,
  streamChatMessageApi,
} from "./chatApi";

interface ChatState {
  sessions: ChatSession[];
  activeSessionId: string | null;
  messagesBySession: Record<string, ChatMessage[]>;
  streamingSessionId: string | null;
  streamingContent: string;
  streamingSources: import("../../types/chat").SourceCitation[];
  loadingSessions: boolean;
  loadingMessages: boolean;
  error: string | null;
}

const initialState: ChatState = {
  sessions: [],
  activeSessionId: null,
  messagesBySession: {},
  streamingSessionId: null,
  streamingContent: "",
  streamingSources: [],
  loadingSessions: false,
  loadingMessages: false,
  error: null,
};

let activeAbortController: AbortController | null = null;

function extractError(error: unknown, fallback: string): string {
  if (error instanceof Error && error.message) {
    return error.message;
  }
  return fallback;
}

export const loadSessions = createAsyncThunk<ChatSession[]>(
  "chat/loadSessions",
  async (_, { rejectWithValue }) => {
    try {
      return await fetchSessionsApi();
    } catch (error) {
      return rejectWithValue(extractError(error, "Failed to load conversations."));
    }
  }
);

export const createNewSession = createAsyncThunk<ChatSession, string | undefined>(
  "chat/createNewSession",
  async (title, { rejectWithValue }) => {
    try {
      return await createSessionApi(title);
    } catch (error) {
      return rejectWithValue(extractError(error, "Failed to create conversation."));
    }
  }
);

export const selectSession = createAsyncThunk<
  {
    sessionId: string;
    messages: ChatMessage[];
    hasSummary: boolean;
    totalTokens: number;
  },
  string
>("chat/selectSession", async (sessionId, { rejectWithValue }) => {
  try {
    const detail = await fetchSessionDetailApi(sessionId);
    return {
      sessionId: detail.id,
      messages: detail.messages,
      hasSummary: Boolean(detail.has_summary),
      totalTokens: detail.total_tokens ?? 0,
    };
  } catch (error) {
    return rejectWithValue(extractError(error, "Failed to load conversation history."));
  }
});

export const renameSession = createAsyncThunk<
  ChatSession,
  { sessionId: string; title: string }
>("chat/renameSession", async ({ sessionId, title }, { rejectWithValue }) => {
  try {
    return await renameSessionApi(sessionId, title);
  } catch (error) {
    return rejectWithValue(extractError(error, "Failed to rename conversation."));
  }
});

export const removeSession = createAsyncThunk<string, string>(
  "chat/removeSession",
  async (sessionId, { rejectWithValue }) => {
    try {
      await deleteSessionApi(sessionId);
      return sessionId;
    } catch (error) {
      return rejectWithValue(extractError(error, "Failed to delete conversation."));
    }
  }
);

export const sendChatMessage = createAsyncThunk<
  void,
  { sessionId?: string | null; message: string; useDocuments?: boolean }
>(
  "chat/sendChatMessage",
  async ({ sessionId, message, useDocuments = false }, { dispatch, rejectWithValue }) => {
    let targetSessionId = sessionId || null;

    if (!targetSessionId) {
      const created = await dispatch(createNewSession(undefined)).unwrap();
      targetSessionId = created.id;
    }

    const tempUserId = `temp-user-${Date.now()}`;
    dispatch(
      addOptimisticUserMessage({
        id: tempUserId,
        session_id: targetSessionId,
        role: "user",
        content: message,
        token_count: null,
        created_at: new Date().toISOString(),
      })
    );
    dispatch(startStreaming(targetSessionId));

    const controller = new AbortController();
    activeAbortController = controller;
    let streamErrorMessage: string | null = null;

    try {
      await streamChatMessageApi({
        sessionId: targetSessionId,
        message,
        useDocuments,
        signal: controller.signal,
        onEvent: (event) => {
          switch (event.event) {
            case "user_message":
              dispatch(
                replaceTempUserMessage({
                  tempId: tempUserId,
                  saved: event.data.message,
                })
              );
              break;
            case "status":
              if (event.data.memory && targetSessionId) {
                dispatch(
                  applySessionMemoryMeta({
                    sessionId: targetSessionId,
                    hasSummary:
                      event.data.memory.has_summary || event.data.memory.summary_updated,
                  })
                );
              }
              break;
            case "token":
              dispatch(appendStreamToken(event.data.text));
              break;
            case "sources":
              dispatch(setStreamingSources(event.data.sources));
              break;
            case "title":
              dispatch(
                applySessionTitle({
                  sessionId: event.data.session_id,
                  title: event.data.title,
                })
              );
              break;
            case "done":
              dispatch(
                finishStreaming({
                  sessionId: targetSessionId!,
                  assistantMessage: event.data.message,
                })
              );
              break;
            case "error":
              streamErrorMessage = event.data.message;
              dispatch(failStreaming({ error: event.data.message }));
              break;
            default:
              break;
          }
        },
      });
    } catch (error) {
      if (controller.signal.aborted) {
        dispatch(commitCancelledStream({ sessionId: targetSessionId }));
        // Sync persisted partial response from server if saved during disconnect
        void dispatch(selectSession(targetSessionId));
        return;
      }
      const msg = streamErrorMessage || extractError(error, "Failed to stream response.");
      dispatch(failStreaming({ error: msg }));
      return rejectWithValue(msg);
    } finally {
      if (activeAbortController === controller) {
        activeAbortController = null;
      }
    }

    if (streamErrorMessage) {
      return rejectWithValue(streamErrorMessage);
    }
  }
);

export function abortActiveStream(): void {
  if (activeAbortController) {
    activeAbortController.abort();
  }
}

const chatSlice = createSlice({
  name: "chat",
  initialState,
  reducers: {
    clearChatError: (state) => {
      state.error = null;
    },
    setActiveSession: (state, action: PayloadAction<string | null>) => {
      state.activeSessionId = action.payload;
      state.error = null;
    },
    addOptimisticUserMessage: (state, action: PayloadAction<ChatMessage>) => {
      const sid = action.payload.session_id;
      if (!state.messagesBySession[sid]) {
        state.messagesBySession[sid] = [];
      }
      state.messagesBySession[sid].push(action.payload);
      state.error = null;
    },
    replaceTempUserMessage: (
      state,
      action: PayloadAction<{ tempId: string; saved: ChatMessage }>
    ) => {
      const { tempId, saved } = action.payload;
      const list = state.messagesBySession[saved.session_id];
      if (!list) {
        state.messagesBySession[saved.session_id] = [saved];
        return;
      }
      const idx = list.findIndex((m) => m.id === tempId);
      if (idx !== -1) {
        list[idx] = saved;
      }
      const session = state.sessions.find((s) => s.id === saved.session_id);
      if (session) {
        session.updated_at = saved.created_at;
        session.message_count += 1;
      }
    },
    startStreaming: (state, action: PayloadAction<string>) => {
      state.streamingSessionId = action.payload;
      state.streamingContent = "";
      state.streamingSources = [];
      state.error = null;
    },
    appendStreamToken: (state, action: PayloadAction<string>) => {
      state.streamingContent += action.payload;
    },
    setStreamingSources: (state, action: PayloadAction<import("../../types/chat").SourceCitation[]>) => {
      state.streamingSources = action.payload;
    },
    applySessionMemoryMeta: (
      state,
      action: PayloadAction<{ sessionId: string; hasSummary: boolean }>
    ) => {
      const session = state.sessions.find((s) => s.id === action.payload.sessionId);
      if (session) {
        session.has_summary = action.payload.hasSummary;
      }
    },
    applySessionTitle: (
      state,
      action: PayloadAction<{ sessionId: string; title: string }>
    ) => {
      const session = state.sessions.find((s) => s.id === action.payload.sessionId);
      if (session) {
        session.title = action.payload.title;
      }
    },
    finishStreaming: (
      state,
      action: PayloadAction<{ sessionId: string; assistantMessage: ChatMessage | null }>
    ) => {
      const { sessionId, assistantMessage } = action.payload;
      if (assistantMessage) {
        if (!state.messagesBySession[sessionId]) {
          state.messagesBySession[sessionId] = [];
        }
        state.messagesBySession[sessionId].push(assistantMessage);
        const session = state.sessions.find((s) => s.id === sessionId);
        if (session) {
          session.updated_at = assistantMessage.created_at;
          session.message_count += 1;
          session.total_tokens =
            (session.total_tokens ?? 0) + (assistantMessage.token_count ?? 0);
        }
      }
      state.streamingSessionId = null;
      state.streamingContent = "";
      state.streamingSources = [];
    },
    commitCancelledStream: (state, action: PayloadAction<{ sessionId: string }>) => {
      const { sessionId } = action.payload;
      const partial = state.streamingContent.trim();
      if (partial) {
        if (!state.messagesBySession[sessionId]) {
          state.messagesBySession[sessionId] = [];
        }
        state.messagesBySession[sessionId].push({
          id: `cancelled-${Date.now()}`,
          session_id: sessionId,
          role: "assistant",
          content: partial,
          token_count: null,
          created_at: new Date().toISOString(),
        });
      }
      state.streamingSessionId = null;
      state.streamingContent = "";
      state.streamingSources = [];
    },
    failStreaming: (state, action: PayloadAction<{ error: string }>) => {
      state.streamingSessionId = null;
      state.streamingContent = "";
      state.streamingSources = [];
      state.error = action.payload.error;
    },
  },
  extraReducers: (builder) => {
    builder
      .addCase(loadSessions.pending, (state) => {
        state.loadingSessions = true;
        state.error = null;
      })
      .addCase(loadSessions.fulfilled, (state, action) => {
        state.loadingSessions = false;
        state.sessions = action.payload;
        if (!state.activeSessionId && action.payload.length > 0) {
          state.activeSessionId = action.payload[0].id;
        }
      })
      .addCase(loadSessions.rejected, (state, action) => {
        state.loadingSessions = false;
        state.error =
          typeof action.payload === "string"
            ? action.payload
            : "Failed to load conversations.";
      })
      .addCase(createNewSession.fulfilled, (state, action) => {
        state.sessions.unshift(action.payload);
        state.activeSessionId = action.payload.id;
        state.messagesBySession[action.payload.id] = [];
        state.error = null;
      })
      .addCase(selectSession.pending, (state, action) => {
        state.activeSessionId = action.meta.arg;
        state.loadingMessages = true;
        state.error = null;
      })
      .addCase(selectSession.fulfilled, (state, action) => {
        state.loadingMessages = false;
        state.messagesBySession[action.payload.sessionId] = action.payload.messages;
        const session = state.sessions.find((s) => s.id === action.payload.sessionId);
        if (session) {
          session.has_summary = action.payload.hasSummary;
          session.total_tokens = action.payload.totalTokens;
        }
      })
      .addCase(selectSession.rejected, (state, action) => {
        state.loadingMessages = false;
        state.error =
          typeof action.payload === "string"
            ? action.payload
            : "Failed to load messages.";
      })
      .addCase(renameSession.fulfilled, (state, action) => {
        const idx = state.sessions.findIndex((s) => s.id === action.payload.id);
        if (idx !== -1) {
          state.sessions[idx] = action.payload;
        }
      })
      .addCase(removeSession.fulfilled, (state, action) => {
        const removedId = action.payload;
        state.sessions = state.sessions.filter((s) => s.id !== removedId);
        delete state.messagesBySession[removedId];
        if (state.activeSessionId === removedId) {
          state.activeSessionId = state.sessions[0]?.id ?? null;
        }
      })
      .addCase(logoutUser.fulfilled, () => initialState)
      .addCase(logoutUser.rejected, () => initialState);
  },
});

export const {
  addOptimisticUserMessage,
  appendStreamToken,
  applySessionMemoryMeta,
  applySessionTitle,
  clearChatError,
  commitCancelledStream,
  failStreaming,
  finishStreaming,
  replaceTempUserMessage,
  setActiveSession,
  setStreamingSources,
  startStreaming,
} = chatSlice.actions;

export default chatSlice.reducer;
