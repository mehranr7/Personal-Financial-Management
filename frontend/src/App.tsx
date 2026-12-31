import { lazy, Suspense } from "react";
import { Route, Routes } from "react-router-dom";
import { AppLayout } from "@/components/layout";

const OverviewPage = lazy(() => import("@/pages/overview").then((module) => ({ default: module.OverviewPage })));
const TransactionsPage = lazy(() => import("@/pages/transactions").then((module) => ({ default: module.TransactionsPage })));
const CategoriesPage = lazy(() => import("@/pages/categories").then((module) => ({ default: module.CategoriesPage })));
const CategoryDetailPage = lazy(() => import("@/pages/category-detail").then((module) => ({ default: module.CategoryDetailPage })));
const AccountsPage = lazy(() => import("@/pages/accounts").then((module) => ({ default: module.AccountsPage })));
const InsightsPage = lazy(() => import("@/pages/insights"));
const AnalyticsPage = lazy(() => import("@/pages/analytics").then((module) => ({ default: module.AnalyticsPage })));
const BudgetsPage = lazy(() => import("@/pages/budgets").then((module) => ({ default: module.BudgetsPage })));
const SubscriptionsPage = lazy(() => import("@/pages/subscriptions").then((module) => ({ default: module.SubscriptionsPage })));
const GoalsPage = lazy(() => import("@/pages/goals").then((module) => ({ default: module.GoalsPage })));
const PlannerPage = lazy(() => import("@/pages/planner").then((module) => ({ default: module.PlannerPage })));
const PerformancePage = lazy(() => import("@/pages/forecast-performance"));
const MonthlyPlanPage = lazy(() => import("@/pages/monthly-plan").then((module) => ({ default: module.MonthlyPlanPage })));
const WhatIfPage = lazy(() => import("@/pages/what-if").then((module) => ({ default: module.WhatIfPage })));
const ForecastSettingsPage = lazy(() => import("@/pages/monthly-plan").then((module) => ({ default: module.ForecastSettingsPage })));
const ImportsPage = lazy(() => import("@/pages/imports").then((module) => ({ default: module.ImportsPage })));
const NotFoundPage = lazy(() => import("@/pages/not-found").then((module) => ({ default: module.NotFoundPage })));
const Devices = lazy(() => import("@/pages/devices"));

function PageFallback() {
  return (
    <div className="space-y-4" role="status" aria-label="Loading page">
      <div className="h-7 w-52 animate-pulse rounded-lg bg-slate-200" />
      <div className="h-32 animate-pulse rounded-2xl border bg-white" />
    </div>
  );
}

export default function App({Layout = AppLayout, Home = OverviewPage as React.ComponentType}: {
  Layout?: React.ComponentType; Home?: React.ComponentType;
}) {
  return (
    <Suspense fallback={<PageFallback />}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Home />} />
          <Route path="transactions" element={<TransactionsPage />} />
          <Route path="categories" element={<CategoriesPage />} />
          <Route path="categories/:categoryId" element={<CategoryDetailPage />} />
          <Route path="accounts" element={<AccountsPage />} />
          <Route path="analytics" element={<AnalyticsPage />} />
          <Route path="insights" element={<InsightsPage />} />
          <Route path="budgets" element={<BudgetsPage />} />
          <Route path="subscriptions" element={<SubscriptionsPage />} />
          <Route path="planner" element={<PlannerPage />} />
          <Route path="monthly-plan" element={<MonthlyPlanPage />} />
          <Route path="forecast-performance" element={<PerformancePage />} />
          <Route path="what-if" element={<WhatIfPage />} />
          <Route path="forecast-settings" element={<ForecastSettingsPage />} />
          <Route path="goals" element={<GoalsPage />} />
          <Route path="imports" element={<ImportsPage />} />
          {Layout === AppLayout && <Route path="devices" element={<Devices />} />}
          <Route path="*" element={<NotFoundPage />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
