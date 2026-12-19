export interface ChatMessage {
  id: string;
  session_id: string;
  role: "user" | "assistant" | "system";
  content: string;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  token_count: number | null;
  citations?: SourceCitation[] | null;
  created_at: string;
}

export interface SourceCitation {
  document_id: string;
  filename: string;
  page_number: number;
}

export interface ChatSession {
  id: string;
  title: string;
  system_prompt: string | null;
  has_summary?: boolean;
  created_at: string;
  updated_at: string;
  message_count: number;
  total_tokens?: number;
}

export interface ChatSessionDetail extends ChatSession {
  summary?: string | null;
  messages: ChatMessage[];
}

export interface MemoryStatusMeta {
  has_summary: boolean;
  summary_updated: boolean;
  window_messages: number;
  prompt_tokens: number;
}

export type ChatStreamEvent =
  | { event: "user_message"; data: { message: ChatMessage } }
  | { event: "status"; data: { stage: string; memory?: MemoryStatusMeta } }
  | { event: "token"; data: { text: string } }
  | { event: "sources"; data: { sources: SourceCitation[] } }
  | { event: "title"; data: { session_id: string; title: string } }
  | {
      event: "done";
      data: {
        message: ChatMessage | null;
        cancelled: boolean;
        usage?: {
          prompt_tokens: number | null;
          completion_tokens: number | null;
          total_tokens: number | null;
        };
      };
    }
  | { event: "error"; data: { code: string; message: string; status?: number } };
