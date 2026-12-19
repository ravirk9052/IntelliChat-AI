import { useEffect } from "react";
import { useAppDispatch, useAppSelector } from "../../../app/hooks";
import { fetchCurrentUser, logoutUser } from "../../auth/authSlice";
import { fetchBackendHealth } from "../../system/systemSlice";

export function DashboardPage() {
  const dispatch = useAppDispatch();
  const { user, loading: authLoading } = useAppSelector((state) => state.auth);
  const { health, loading: healthLoading, error: healthError } = useAppSelector(
    (state) => state.system
  );

  useEffect(() => {
    void dispatch(fetchBackendHealth());
  }, [dispatch]);

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
      <section className="w-full max-w-2xl rounded-2xl border border-slate-800 bg-slate-900/75 p-8 shadow-xl space-y-6">
        <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-5">
          <div>
            <p className="text-xs font-semibold uppercase tracking-widest text-indigo-400">
              Phase 2 · Authenticated Workspace
            </p>
            <h1 className="mt-1 text-2xl font-bold tracking-tight text-white">
              IntelliChat AI
            </h1>
          </div>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => void dispatch(fetchCurrentUser())}
              className="rounded-xl border border-slate-700 bg-slate-800 px-3.5 py-2 text-xs font-medium text-slate-200 transition hover:bg-slate-700"
            >
              Verify Session
            </button>
            <button
              type="button"
              disabled={authLoading}
              onClick={() => void dispatch(logoutUser())}
              className="rounded-xl bg-rose-600/90 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-rose-500 disabled:opacity-50"
            >
              {authLoading ? "Signing out..." : "Sign out"}
            </button>
          </div>
        </header>

        {user && (
          <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
            <h2 className="text-sm font-semibold text-slate-200">
              Authenticated User
            </h2>
            <dl className="mt-3 grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
              <div className="rounded-lg bg-slate-900 p-3">
                <dt className="text-slate-400">Full Name</dt>
                <dd className="mt-1 font-medium text-slate-100">
                  {user.full_name}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900 p-3">
                <dt className="text-slate-400">Email</dt>
                <dd className="mt-1 font-medium text-slate-100">{user.email}</dd>
              </div>
              <div className="rounded-lg bg-slate-900 p-3">
                <dt className="text-slate-400">User ID</dt>
                <dd className="mt-1 truncate font-mono text-slate-300">
                  {user.id}
                </dd>
              </div>
              <div className="rounded-lg bg-slate-900 p-3">
                <dt className="text-slate-400">Status</dt>
                <dd className="mt-1 font-semibold text-emerald-400">
                  {user.is_active ? "Active" : "Inactive"}
                </dd>
              </div>
            </dl>
          </div>
        )}

        <div className="rounded-xl border border-slate-800 bg-slate-950/70 p-4">
          <div className="flex items-center justify-between">
            <span className="text-sm font-medium text-slate-300">
              Backend API Status
            </span>
            <button
              type="button"
              onClick={() => void dispatch(fetchBackendHealth())}
              disabled={healthLoading}
              className="rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-indigo-500 disabled:opacity-50"
            >
              {healthLoading ? "Checking..." : "Recheck"}
            </button>
          </div>

          {health && (
            <p className="mt-3 text-xs text-slate-300">
              Connected to <span className="font-semibold text-emerald-400">{health.app}</span>{" "}
              v{health.version} ({health.environment})
            </p>
          )}
          {healthError && (
            <p className="mt-3 text-xs text-rose-300">{healthError}</p>
          )}
        </div>
      </section>
    </main>
  );
}
