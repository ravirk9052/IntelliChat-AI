import { apiRequest, authorizedFetch, getAccessToken, ApiError } from "../../services/apiClient";

export interface ChatDocument {
  id: string;
  session_id: string;
  filename: string;
  file_size: number;
  page_count: number;
  chunk_count: number;
  status: "processing" | "ready" | "failed";
  error_message?: string | null;
  created_at: string;
}

export function listDocumentsApi(sessionId: string): Promise<ChatDocument[]> {
  return apiRequest(`/api/v1/sessions/${sessionId}/documents`);
}

export function deleteDocumentApi(sessionId: string, documentId: string): Promise<void> {
  return apiRequest(`/api/v1/sessions/${sessionId}/documents/${documentId}`, { method: "DELETE" });
}

export async function uploadDocumentApi(
  sessionId: string,
  file: File,
  onProgress: (percent: number) => void
): Promise<ChatDocument> {
  const send = (retried = false): Promise<ChatDocument> => new Promise((resolve, reject) => {
    const request = new XMLHttpRequest();
    request.open("POST", `${import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"}/api/v1/sessions/${sessionId}/documents`);
    request.withCredentials = true;
    const token = getAccessToken();
    if (token) request.setRequestHeader("Authorization", `Bearer ${token}`);
    request.upload.onprogress = (event) => {
      if (event.lengthComputable) onProgress(Math.round((event.loaded / event.total) * 100));
    };
    request.onerror = () => reject(new Error("Network error while uploading PDF."));
    request.onabort = () => reject(new Error("PDF upload was cancelled."));
    request.onload = async () => {
      if (request.status === 401 && !retried) {
        try {
          await authorizedFetch("/api/v1/sessions");
          resolve(await send(true));
        } catch (error) { reject(error); }
        return;
      }
      if (request.status < 200 || request.status >= 300) {
        let message = `Upload failed with HTTP ${request.status}`;
        try { message = JSON.parse(request.responseText).detail || message; } catch { /* use status fallback */ }
        reject(new ApiError(message, request.status));
        return;
      }
      try { resolve(JSON.parse(request.responseText) as ChatDocument); }
      catch { reject(new Error("The server returned an invalid upload response.")); }
    };
    const body = new FormData();
    body.append("file", file);
    request.send(body);
  });
  return send();
}
