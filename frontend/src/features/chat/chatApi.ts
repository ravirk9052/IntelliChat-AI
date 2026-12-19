import { ApiError, apiRequest, authorizedFetch } from "../../services/apiClient";
import type {
  ChatSession,
  ChatSessionDetail,
  ChatStreamEvent,
} from "../../types/chat";

export function fetchSessionsApi(): Promise<ChatSession[]> {
  return apiRequest<ChatSession[]>("/api/v1/sessions", { method: "GET" });
}

export function createSessionApi(title?: string): Promise<ChatSession> {
  return apiRequest<ChatSession>("/api/v1/sessions", {
    method: "POST",
    body: JSON.stringify(title ? { title } : {}),
  });
}

export function fetchSessionDetailApi(sessionId: string): Promise<ChatSessionDetail> {
  return apiRequest<ChatSessionDetail>(`/api/v1/sessions/${sessionId}`, {
    method: "GET",
  });
}

export function renameSessionApi(sessionId: string, title: string): Promise<ChatSession> {
  return apiRequest<ChatSession>(`/api/v1/sessions/${sessionId}`, {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function deleteSessionApi(sessionId: string): Promise<void> {
  return apiRequest<void>(`/api/v1/sessions/${sessionId}`, {
    method: "DELETE",
  });
}

interface StreamChatParams {
  sessionId: string;
  message: string;
  useDocuments?: boolean;
  signal: AbortSignal;
  onEvent: (event: ChatStreamEvent) => void;
}

export async function streamChatMessageApi({
  sessionId,
  message,
  useDocuments = false,
  signal,
  onEvent,
}: StreamChatParams): Promise<void> {
  const response = await authorizedFetch(`/api/v1/sessions/${sessionId}/chat/stream`, {
    method: "POST",
    headers: { Accept: "text/event-stream" },
    body: JSON.stringify({ message, use_documents: useDocuments }),
    signal,
  });

  if (!response.ok) {
    let detail = `Streaming failed with HTTP ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (typeof payload.detail === "string") {
        detail = payload.detail;
      }
    } catch {
      // Ignore non-JSON error payload
    }
    throw new ApiError(detail, response.status);
  }

  if (!response.body) {
    throw new Error("Streaming response body is unavailable.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8");
  let buffer = "";

  const processBlock = (rawBlock: string) => {
    const trimmed = rawBlock.trim();
    if (!trimmed) {
      return;
    }

    let eventName = "message";
    const dataLines: string[] = [];

    for (const line of trimmed.split(/\r?\n/)) {
      if (line.startsWith("event:")) {
        eventName = line.slice("event:".length).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice("data:".length).trim());
      }
    }

    if (dataLines.length === 0) {
      return;
    }

    const parsed = JSON.parse(dataLines.join("\n")) as Record<string, unknown>;
    onEvent({ event: eventName, data: parsed } as ChatStreamEvent);
  };

  while (true) {
    const { value, done } = await reader.read();
    if (done) {
      break;
    }

    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split(/\r?\n\r?\n/);
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      processBlock(part);
    }
  }

  buffer += decoder.decode();
  if (buffer.trim()) {
    processBlock(buffer);
  }
}
