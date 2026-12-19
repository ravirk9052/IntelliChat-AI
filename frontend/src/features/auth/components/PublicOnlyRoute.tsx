import { Navigate, Outlet } from "react-router-dom";
import { useAppSelector } from "../../../app/hooks";

export function PublicOnlyRoute() {
  const { isAuthenticated, initializing } = useAppSelector((state) => state.auth);

  if (initializing) {
    return (
      <div className="min-h-screen bg-slate-950 flex items-center justify-center p-6">
        <div className="flex items-center gap-3 text-sm text-slate-300">
          <span className="h-5 w-5 animate-spin rounded-full border-2 border-indigo-500/30 border-t-indigo-400" />
          <span>Loading...</span>
        </div>
      </div>
    );
  }

  if (isAuthenticated) {
    return <Navigate to="/" replace />;
  }

  return <Outlet />;
}
