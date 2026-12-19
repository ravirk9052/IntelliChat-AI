import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { apiRequest } from "../../../services/apiClient";

type UsageData = { days: number; daily: Array<{ day: string; provider: string; model: string; requests: number; prompt_tokens: number; completion_tokens: number; total_tokens: number; avg_duration_ms: number; errors: number }>; tools: Array<{ tool_name: string; status: string; count: number }> };
type ProviderData = { days: number; providers: Array<{ provider: string; model: string; requests: number; errors: number; avg_duration_ms: number; avg_time_to_first_token_ms: number }> };

export function AnalyticsPage() {
  const [usage, setUsage] = useState<UsageData | null>(null);
  const [providers, setProviders] = useState<ProviderData | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    Promise.all([
      apiRequest<UsageData>("/api/v1/analytics/usage?days=30"),
      apiRequest<ProviderData>("/api/v1/analytics/providers?days=7"),
    ]).then(([u, p]) => { setUsage(u); setProviders(p); }).catch((e: unknown) => {
      setError(e instanceof Error ? e.message : "Analytics could not be loaded.");
    });
  }, []);
  const totalTokens = usage?.daily.reduce((sum, row) => sum + Number(row.total_tokens || 0), 0) ?? 0;
  const totalRequests = usage?.daily.reduce((sum, row) => sum + Number(row.requests || 0), 0) ?? 0;
  return <main className="min-h-screen bg-slate-950 p-6 text-slate-100 sm:p-10">
    <div className="mx-auto max-w-5xl space-y-6">
      <header className="flex items-center justify-between"><div><p className="text-xs uppercase tracking-widest text-indigo-400">Phase 6 · Usage & reliability</p><h1 className="text-2xl font-bold">Token analytics</h1></div><Link to="/" className="rounded-lg border border-slate-700 px-3 py-2 text-sm">Back to chat</Link></header>
      {error && <p role="alert" className="rounded-lg bg-rose-950 p-4 text-rose-200">{error}</p>}
      {!usage && !error && <p className="text-slate-400">Loading analytics…</p>}
      {usage && <><section className="grid gap-4 sm:grid-cols-3">{[["Tokens, 30 days", totalTokens.toLocaleString()], ["Provider requests", totalRequests.toLocaleString()], ["Tracked tools", usage.tools.reduce((n, t) => n + t.count, 0).toLocaleString()]].map(([label, value]) => <div key={label} className="rounded-xl border border-slate-800 bg-slate-900 p-5"><p className="text-sm text-slate-400">{label}</p><p className="mt-2 text-2xl font-semibold">{value}</p></div>)}</section>
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5"><h2 className="mb-4 font-semibold">Provider health · last 7 days</h2><div className="overflow-x-auto"><table className="w-full text-left text-sm"><thead className="text-slate-400"><tr><th className="p-2">Provider / model</th><th>Requests</th><th>Errors</th><th>Avg latency</th><th>Avg first token</th></tr></thead><tbody>{providers?.providers.map((p) => <tr key={`${p.provider}-${p.model}`} className="border-t border-slate-800"><td className="p-2">{p.provider} · {p.model}</td><td>{p.requests}</td><td>{p.errors}</td><td>{Math.round(p.avg_duration_ms)} ms</td><td>{Math.round(p.avg_time_to_first_token_ms)} ms</td></tr>)}</tbody></table>{providers?.providers.length === 0 && <p className="py-4 text-slate-400">No provider requests recorded yet.</p>}</div></section>
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5"><h2 className="mb-4 font-semibold">Daily token usage · last 30 days</h2><div className="space-y-2">{usage.daily.map((row) => <div key={`${row.day}-${row.provider}-${row.model}`} className="flex justify-between border-b border-slate-800 py-2 text-sm"><span>{row.day} · {row.provider}/{row.model}</span><span>{Number(row.total_tokens || 0).toLocaleString()} tokens</span></div>)}</div>{usage.daily.length === 0 && <p className="text-slate-400">Usage will appear after your next chat request.</p>}</section>
      <section className="rounded-xl border border-slate-800 bg-slate-900 p-5"><h2 className="mb-3 font-semibold">Tool activity</h2>{usage.tools.length ? usage.tools.map((tool) => <p key={`${tool.tool_name}-${tool.status}`} className="text-sm text-slate-300">{tool.tool_name}: {tool.count} {tool.status}</p>) : <p className="text-sm text-slate-400">No tools invoked in this period.</p>}</section></>}
    </div>
  </main>;
}
