import { FormEvent, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAppDispatch, useAppSelector } from "../../../app/hooks";
import { AlertBanner } from "../../../components/ui/AlertBanner";
import { FormInput } from "../../../components/ui/FormInput";
import { SubmitButton } from "../../../components/ui/SubmitButton";
import { clearAuthError, registerUser } from "../authSlice";

interface RegisterErrors {
  fullName?: string;
  email?: string;
  password?: string;
  confirmPassword?: string;
}

export function RegisterPage() {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const { loading, error } = useAppSelector((state) => state.auth);

  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [fieldErrors, setFieldErrors] = useState<RegisterErrors>({});

  useEffect(() => {
    dispatch(clearAuthError());
  }, [dispatch]);

  const validate = (): boolean => {
    const nextErrors: RegisterErrors = {};
    const trimmedName = fullName.trim();
    const trimmedEmail = email.trim();

    if (trimmedName.length < 2) {
      nextErrors.fullName = "Full name must be at least 2 characters.";
    }
    if (!trimmedEmail || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(trimmedEmail)) {
      nextErrors.email = "Please enter a valid email address.";
    }
    if (password.length < 8) {
      nextErrors.password = "Password must be at least 8 characters.";
    } else if (!/[A-Za-z]/.test(password) || !/\d/.test(password)) {
      nextErrors.password =
        "Password must include at least one letter and one number.";
    }
    if (confirmPassword !== password) {
      nextErrors.confirmPassword = "Passwords do not match.";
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
      registerUser({
        full_name: fullName.trim(),
        email: email.trim(),
        password,
      })
    );

    if (registerUser.fulfilled.match(result)) {
      navigate("/", { replace: true });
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
            Create your account
          </h1>
          <p className="mt-1.5 text-sm text-slate-400">
            Register to access persistent sessions and AI workflows.
          </p>
        </div>

        <form onSubmit={handleSubmit} className="mt-6 space-y-4" noValidate>
          {error && <AlertBanner message={error} />}

          <FormInput
            label="Full name"
            name="full_name"
            type="text"
            value={fullName}
            onChange={(value) => {
              setFullName(value);
              if (fieldErrors.fullName) {
                setFieldErrors((prev) => ({ ...prev, fullName: undefined }));
              }
            }}
            placeholder="Alex Rivera"
            autoComplete="name"
            error={fieldErrors.fullName}
            disabled={loading}
          />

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
            placeholder="At least 8 characters with a number"
            autoComplete="new-password"
            error={fieldErrors.password}
            disabled={loading}
          />

          <FormInput
            label="Confirm password"
            name="confirm_password"
            type="password"
            value={confirmPassword}
            onChange={(value) => {
              setConfirmPassword(value);
              if (fieldErrors.confirmPassword) {
                setFieldErrors((prev) => ({
                  ...prev,
                  confirmPassword: undefined,
                }));
              }
            }}
            placeholder="Re-enter your password"
            autoComplete="new-password"
            error={fieldErrors.confirmPassword}
            disabled={loading}
          />

          <div className="pt-1">
            <SubmitButton
              label="Create account"
              loadingLabel="Creating account..."
              loading={loading}
            />
          </div>
        </form>

        <p className="mt-6 text-center text-sm text-slate-400">
          Already have an account?{" "}
          <Link
            to="/login"
            className="font-medium text-indigo-400 transition hover:text-indigo-300"
          >
            Sign in
          </Link>
        </p>
      </section>
    </main>
  );
}
