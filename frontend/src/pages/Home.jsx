import useSystemStatus from "../hooks/useSystemStatus.js";

export default function Home() {
  const { status, message } = useSystemStatus();

  return (
    <section className="text-center py-5">
      <h1 className="display-5 fw-bold">Krikbuzz Live</h1>
      <p className="lead text-muted">Your Real-Time Cricket Match Centre</p>

      <p className="mt-4">
        <span className="fw-semibold">System Status: </span>
        <span
          className={
            status === "ready" ? "text-success" : "text-secondary"
          }
        >
          {message}
        </span>
      </p>
    </section>
  );
}
