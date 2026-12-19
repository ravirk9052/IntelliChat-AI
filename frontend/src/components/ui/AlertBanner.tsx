interface AlertBannerProps {
  message: string;
  variant?: "error" | "info";
}

export function AlertBanner({ message, variant = "error" }: AlertBannerProps) {
  const styles =
    variant === "error"
      ? "border-rose-900/70 bg-rose-950/50 text-rose-300"
      : "border-indigo-900/70 bg-indigo-950/50 text-indigo-200";

  return (
    <div
      role="alert"
      className={`rounded-xl border px-3.5 py-2.5 text-xs leading-relaxed ${styles}`}
    >
      {message}
    </div>
  );
}
