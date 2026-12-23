import { Link, Navigate, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "../../context/AuthContext.jsx";
import ErrorMessage from "../feedback/ErrorMessage.jsx";
import FullPageLoader from "../feedback/FullPageLoader.jsx";

export function resolveSafeRedirect(fromLocation, fallback = "/matches") {
  if (!fromLocation || typeof fromLocation.pathname !== "string") {
    return fallback;
  }
  const path = `${fromLocation.pathname}${fromLocation.search || ""}`;
  if (
    !path.startsWith("/") ||
    path.startsWith("//") ||
    fromLocation.pathname === "/login" ||
    fromLocation.pathname === "/signup"
  ) {
    return fallback;
  }
  return path;
}

/**
 * PublicRoute: optionally redirects already-authenticated users away from
 * auth entry pages when `redirectIfAuthenticated` is true.
 */
export function PublicRoute({ redirectIfAuthenticated = false, redirectTo, children }) {
  const { isAuthenticated, isInitialized, isAdmin } = useAuth();
  const location = useLocation();
  if (!isInitialized) {
    return <FullPageLoader />;
  }
  if (redirectIfAuthenticated && isAuthenticated) {
    const fallback = redirectTo || (isAdmin ? "/admin" : "/matches");
    const target = resolveSafeRedirect(location.state?.from, fallback);
    return <Navigate to={target} replace />;
  }
  return children || <Outlet />;
}

/**
 * ProtectedRoute: requires an authenticated non-expired client session.
 * Note: backend authorization remains authoritative on every API call.
 */
export function ProtectedRoute({ children }) {
  const { isAuthenticated, isInitialized } = useAuth();
  const location = useLocation();
  if (!isInitialized) {
    return <FullPageLoader />;
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  return children || <Outlet />;
}

/**
 * AdminRoute: UX guard requiring an authenticated user whose login payload
 * carried role === "admin". Backend `get_current_admin` still enforces RBAC.
 */
export function AdminRoute({ children }) {
  const { isAuthenticated, isInitialized, isAdmin } = useAuth();
  const location = useLocation();
  if (!isInitialized) {
    return <FullPageLoader />;
  }
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }
  if (!isAdmin) {
    return (
      <div className="py-4">
        <ErrorMessage
          title="Administrator access required"
          message="Your account does not have permission to view admin pages."
        />
        <div className="mt-3">
          <Link to="/" className="btn btn-kb-secondary btn-sm">
            Return to Home
          </Link>
        </div>
      </div>
    );
  }
  return children || <Outlet />;
}
