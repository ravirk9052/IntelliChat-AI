import { FormEvent, useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAppDispatch, useAppSelector } from "../../../app/hooks";
import { AlertBanner } from "../../../components/ui/AlertBanner";
import { FormInput } from "../../../components/ui/FormInput";
import { SubmitButton } from "../../../components/ui/SubmitButton";
import { clearAuthError, loginUser } from "../authSlice";

interface LocationState {
  from?: { pathname?: string };
}

export function LoginPage() {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const location = useLocation();
  const { loading, error } = useAppSelector((state) => state.auth);

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<{
    email?: string;
    password?: string;
  }>({});

  useEffect(() => {
    dispatch(clearAuthError());
  }, [dispatch]);

  const validate = (): boolean => {
    const nextErrors: { email?: string; password?: string } = {};
    const trimmedEmail = email.trim();
    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      nextErrors.email = "Please enter a valid email address.";
    }
    if (!password) {
      nextErrors.password = "Password is required.";
    }
    setFieldErrors(nextErrors);
    return Object.keys(nextErrors).length === 0;
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!validate()) {
      return;
    }

    const result = await dispatch(
      loginUser({ email: email.trim(), password })
    );
    if (loginUser.fulfilled.match(result)) {
      const fromPath = (location.state as LocationState | null)?.from?.pathname || "/";
      navigate(fromPath, { replace: true });
    }
  };

  return (
    <main className="min-h-screen bg-slate-950 text-slate-100 flex items-center justify-center p-6">
      <section className="w-full max-w-md rounded-2xl border border-slate-800 bg-slate-900/75 p-8 shadow-xl">
        <div>
          <p className="text-xs font-semibold uppercase tracking-widest text-indigo-400">
            IntelliChat AI
          </p>
          <h1 className="mt-1.5 text-2xl font-bold tracking-tight text-white">
            Sign in to your account
          </h1>
          <p className="mt-1.5 text-sm text-slate-400">
            Welcome back. Enter your credentials to continue.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
          {error && <AlertBanner message={error} />}

          <FormInput
            label="Email address"
            name="email"
            type="email"
            value={email}
            onChange={(value) => {
              setEmail(value);
              if (fieldErrors.email) {
                setFieldErrors((prev) => ({ ...prev, email: undefined }));
              }
            }}
            placeholder="you@example.com"
            autoComplete="email"
            error={fieldErrors.email}
            disabled={loading}
          />

          <FormInput
            label="Password"
            name="password"
            type="password"
            value={password}
            onChange={(value) => {
              setPassword(value);
              if (fieldErrors.password) {
                setFieldErrors((prev) => ({ ...prev, password: undefined }));
              }
            }}
            placeholder="Enter your password"
            autoComplete="current-password"
            error={fieldErrors.password}
            disabled={loading}
          />

          <div className="pt-1">
            <SubmitButton
              label="Sign in"
              loadingLabel="Signing in..."
              loading={loading}
            />
          </div>
        </form>

        <p className="mt-6 text-center text-sm text-slate-400">
          Don&apos;t have an account?{" "}
          <Link
            to="/register"
            className="font-medium text-indigo-400 transition hover:text-indigo-300"
          >
            Create one
          </Link>
        </p>
      </section>
    </main>
  );
}
