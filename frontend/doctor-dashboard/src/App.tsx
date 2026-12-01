import React from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { getToken } from './shared/api/client';
import { LoginPage } from './pages/LoginPage';
import { TriagePage } from './pages/TriagePage';
import { CohortPage } from './pages/CohortPage';
import { HealthCopilotPage } from './pages/HealthCopilotPage';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { EscalationsPage } from './pages/EscalationsPage';
import { PatientDetailPage } from './pages/PatientDetailPage';

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  if (!getToken()) {
    return <Navigate to="/login" replace />;
  }
  return <>{children}</>;
};

export const App: React.FC = () => {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route
          path="/triage"
          element={
            <ProtectedRoute>
              <TriagePage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/cohort"
          element={
            <ProtectedRoute>
              <CohortPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/copilot"
          element={
            <ProtectedRoute>
              <HealthCopilotPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/analytics"
          element={
            <ProtectedRoute>
              <AnalyticsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/escalations"
          element={
            <ProtectedRoute>
              <EscalationsPage />
            </ProtectedRoute>
          }
        />
        <Route
          path="/patients/:id"
          element={
            <ProtectedRoute>
              <PatientDetailPage />
            </ProtectedRoute>
          }
        />
        <Route path="*" element={<Navigate to="/triage" replace />} />
      </Routes>
    </BrowserRouter>
  );
};
