import { Outlet } from "react-router-dom";

/**
 * Reusable application layout: header, content area and footer.
 * Every page renders inside this shell through <Outlet />.
 */
export default function Layout() {
  return (
    <div className="d-flex flex-column min-vh-100">
      <header className="bg-dark py-2">
        <div className="container">
          <span className="navbar-brand text-white fw-semibold">
            Krikbuzz Live
          </span>
        </div>
      </header>

      <main className="flex-grow-1 py-4">
        <div className="container">
          <Outlet />
        </div>
      </main>

      <footer className="border-top py-3 text-muted small">
        <div className="container">
          Krikbuzz Live &mdash; real-time cricket match centre
        </div>
      </footer>
    </div>
  );
}
