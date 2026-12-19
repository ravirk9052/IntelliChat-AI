import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { AlertBanner } from "../../../components/ui/AlertBanner";
import {
  deleteDocumentApi,
  listDocumentsApi,
  uploadDocumentApi,
  type ChatDocument,
} from "../documentApi";

interface DocumentPanelProps {
  sessionId: string | null;
  onDocumentsChanged: (hasReadyDocuments: boolean) => void;
}

export function DocumentPanel({ sessionId, onDocumentsChanged }: DocumentPanelProps) {
  const [documents, setDocuments] = useState<ChatDocument[]>([]);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const refresh = async () => {
    if (!sessionId) { setDocuments([]); onDocumentsChanged(false); return; }
    try {
      const result = await listDocumentsApi(sessionId);
      setDocuments(result);
      onDocumentsChanged(result.some((document) => document.status === "ready"));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not load documents.");
    }
  };

  useEffect(() => { void refresh(); }, [sessionId]);

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!sessionId || !file) return;
    setError(null);
    setBusy(true);
    setProgress(0);
    try {
      await uploadDocumentApi(sessionId, file, setProgress);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "PDF upload failed.");
    } finally { setBusy(false); }
  };

  const remove = async (documentId: string) => {
    if (!sessionId) return;
    setError(null);
    try {
      await deleteDocumentApi(sessionId, documentId);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not delete document.");
    }
  };

  return (
    <section className="border-b border-slate-800 bg-slate-900/40 px-4 py-3 sm:px-6" aria-label="PDF documents">
      <div className="mx-auto max-w-3xl">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-xs font-semibold text-slate-200">Documents for this chat</h2>
            <p className="mt-0.5 text-[11px] text-slate-500">PDF content is private to this conversation.</p>
          </div>
          <>
            <input ref={inputRef} type="file" accept="application/pdf,.pdf" onChange={upload} className="hidden" />
            <button type="button" disabled={!sessionId || busy} onClick={() => inputRef.current?.click()}
              className="rounded-lg border border-indigo-500/40 bg-indigo-950/60 px-3 py-1.5 text-xs font-medium text-indigo-200 hover:bg-indigo-900/70 disabled:opacity-40">
              {busy ? `Uploading ${progress}%` : "Upload PDF"}
            </button>
          </>
        </div>
        {busy && <div className="mt-2 h-1 overflow-hidden rounded bg-slate-800"><div className="h-full bg-indigo-500 transition-[width]" style={{ width: `${progress}%` }} /></div>}
        {error && <div className="mt-2"><AlertBanner message={error} /></div>}
        {documents.length > 0 && <ul className="mt-2 flex flex-wrap gap-2">
          {documents.map((document) => <li key={document.id} className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-950 px-2.5 py-1.5 text-xs">
            <span className="max-w-52 truncate text-slate-200" title={document.filename}>{document.filename}</span>
            <span className={document.status === "ready" ? "text-emerald-400" : "text-amber-400"}>
              {document.status === "ready" ? `${document.page_count} pages · ready` : document.status}
            </span>
            <button type="button" onClick={() => void remove(document.id)} className="text-slate-500 hover:text-rose-300" aria-label={`Delete ${document.filename}`}>×</button>
          </li>)}
        </ul>}
        {busy && <p className="mt-1 text-[11px] text-slate-500">Extracting pages and preparing searchable chunks…</p>}
      </div>
    </section>
  );
}
