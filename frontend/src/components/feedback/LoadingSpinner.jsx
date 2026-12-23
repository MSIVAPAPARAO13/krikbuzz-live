export default function LoadingSpinner({ label = "Loading...", size = "sm" }) {
  const sizeClass = size === "sm" ? "spinner-border-sm" : "";
  return (
    <div className="d-inline-flex align-items-center gap-2 text-muted" role="status">
      <span
        className={`spinner-border ${sizeClass} text-primary`.trim()}
        aria-hidden="true"
      />
      <span>{label}</span>
    </div>
  );
}
