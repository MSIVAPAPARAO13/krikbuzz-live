import { Outlet } from "react-router-dom";

import PageContainer from "../components/common/PageContainer.jsx";
import AppFooter from "../components/layout/AppFooter.jsx";
import AppNavbar from "../components/navigation/AppNavbar.jsx";

export default function MainLayout() {
  return (
    <div className="d-flex flex-column min-vh-100">
      <a href="#main-content" className="kb-skip-link">
        Skip to main content
      </a>
      <AppNavbar />
      <main id="main-content" className="flex-grow-1 py-4" tabIndex={-1}>
        <PageContainer>
          <Outlet />
        </PageContainer>
      </main>
      <AppFooter />
    </div>
  );
}
