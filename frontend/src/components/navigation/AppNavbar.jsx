import { useState } from "react";
import { Link, NavLink } from "react-router-dom";
import { LogOut, Menu, Radio, Shield, Trophy } from "lucide-react";

import { useAuth } from "../../context/AuthContext.jsx";

export default function AppNavbar() {
  const [menuOpen, setMenuOpen] = useState(false);
  const { isAuthenticated, isAdmin, user, logout } = useAuth();

  const closeMenu = () => setMenuOpen(false);

  return (
    <header className="kb-navbar">
      <nav className="navbar navbar-expand-md navbar-dark" aria-label="Main navigation">
        <div className="container kb-container">
          <Link
            to="/"
            className="navbar-brand d-inline-flex align-items-center gap-2"
            onClick={closeMenu}
          >
            <Radio size={18} aria-hidden="true" />
            <span>Krikbuzz Live</span>
          </Link>

          <button
            type="button"
            className="navbar-toggler"
            aria-controls="kb-main-nav"
            aria-expanded={menuOpen}
            aria-label="Toggle navigation menu"
            onClick={() => setMenuOpen((prev) => !prev)}
          >
            <Menu size={20} aria-hidden="true" />
          </button>

          <div
            id="kb-main-nav"
            className={`collapse navbar-collapse ${menuOpen ? "show" : ""}`.trim()}
          >
            <ul className="navbar-nav me-auto mb-2 mb-md-0 gap-md-1">
              <li className="nav-item">
                <NavLink
                  to="/"
                  end
                  className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`.trim()}
                  onClick={closeMenu}
                >
                  Home
                </NavLink>
              </li>
              <li className="nav-item">
                <NavLink
                  to="/matches"
                  className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`.trim()}
                  onClick={closeMenu}
                >
                  <span className="d-inline-flex align-items-center gap-1">
                    <Trophy size={15} aria-hidden="true" />
                    <span>Matches</span>
                  </span>
                </NavLink>
              </li>
              {isAdmin && (
                <li className="nav-item">
                  <NavLink
                    to="/admin"
                    className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`.trim()}
                    onClick={closeMenu}
                  >
                    <span className="d-inline-flex align-items-center gap-1">
                      <Shield size={15} aria-hidden="true" />
                      <span>Admin</span>
                    </span>
                  </NavLink>
                </li>
              )}
            </ul>

            <div className="d-flex flex-column flex-md-row align-items-md-center gap-2">
              {isAuthenticated ? (
                <>
                  <span className="text-light small px-2">
                    {user?.name}{" "}
                    <span className="badge text-bg-secondary text-uppercase">
                      {user?.role}
                    </span>
                  </span>
                  <button
                    type="button"
                    className="btn btn-outline-light btn-sm d-inline-flex align-items-center gap-1"
                    onClick={() => {
                      logout();
                      closeMenu();
                    }}
                  >
                    <LogOut size={14} aria-hidden="true" />
                    <span>Sign out</span>
                  </button>
                </>
              ) : (
                <>
                  <NavLink
                    to="/login"
                    className="btn btn-outline-light btn-sm"
                    onClick={closeMenu}
                  >
                    Log in
                  </NavLink>
                  <NavLink
                    to="/signup"
                    className="btn btn-kb-primary btn-sm"
                    onClick={closeMenu}
                  >
                    Sign up
                  </NavLink>
                </>
              )}
            </div>
          </div>
        </div>
      </nav>
    </header>
  );
}
