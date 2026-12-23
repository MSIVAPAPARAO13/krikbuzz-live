import { HelmetProvider } from "react-helmet-async";

import ErrorBoundary from "../../components/feedback/ErrorBoundary.jsx";
import { AuthProvider } from "../../context/AuthContext.jsx";

export default function AppProviders({ children, helmetContext }) {
  return (
    <HelmetProvider context={helmetContext}>
      <ErrorBoundary>
        <AuthProvider>{children}</AuthProvider>
      </ErrorBoundary>
    </HelmetProvider>
  );
}
