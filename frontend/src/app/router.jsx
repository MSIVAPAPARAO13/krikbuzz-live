import { Route, Routes } from "react-router-dom";

import {
  AdminRoute,
  PublicRoute,
} from "../components/routing/RouteGuards.jsx";
import MainLayout from "../layouts/MainLayout.jsx";
import AdminDashboardPage from "../pages/AdminDashboardPage.jsx";
import AdminMatchesPage from "../pages/AdminMatchesPage.jsx";
import Home from "../pages/Home.jsx";
import LoginPage from "../pages/LoginPage.jsx";
import MatchDetailPage from "../pages/MatchDetailPage.jsx";
import MatchesPage from "../pages/MatchesPage.jsx";
import NotFoundPage from "../pages/NotFoundPage.jsx";
import SignupPage from "../pages/SignupPage.jsx";

export default function AppRouter() {
  return (
    <Routes>
      <Route element={<MainLayout />}>
        <Route element={<PublicRoute />}>
          <Route path="/" element={<Home />} />
          <Route path="/matches" element={<MatchesPage />} />
          <Route path="/matches/:matchCode" element={<MatchDetailPage />} />
        </Route>

        <Route element={<PublicRoute redirectIfAuthenticated />}>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/signup" element={<SignupPage />} />
        </Route>

        <Route element={<AdminRoute />}>
          <Route path="/admin" element={<AdminDashboardPage />} />
          <Route path="/admin/matches" element={<AdminMatchesPage />} />
          <Route path="/admin/matches/:matchId" element={<AdminMatchesPage />} />
        </Route>

        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
