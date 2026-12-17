import React, { lazy, Suspense } from 'react';
import { Navigate, Route, Routes, useLocation, useNavigate } from 'react-router';
import { Loader2 } from 'lucide-react';
import { useSession } from './state/session';
import { useWorkspace, WorkspaceProvider } from './state/workspace';
import { WorkspaceLayout } from './components/WorkspaceLayout';
import { AuthView, Mode } from './components/AuthView';
import { AuthUser } from './services/api';
import { paths } from './lib/paths';

// Dashboard pages load on demand; the landing page (a new visitor's first screen) ships in the main bundle.
import LandingPage from './pages/LandingPage';
const OverviewPage = lazy(() => import('./pages/OverviewPage'));
const EndpointsPage = lazy(() => import('./pages/EndpointsPage'));
const KnowledgePage = lazy(() => import('./pages/KnowledgePage'));
const RunAgentPage = lazy(() => import('./pages/RunAgentPage'));
const RunsPage = lazy(() => import('./pages/RunsPage'));
const NotFoundPage = lazy(() => import('./pages/NotFoundPage'));

const FullScreenLoader: React.FC<{ label?: string }> = ({ label = 'Loading' }) => (
  <div className="center-screen secondary" role="status">
    <Loader2 size={16} strokeWidth={1.5} className="spin" />
    <span>{label}</span>
  </div>
);

type ReturnState = { from?: string } | null;

/** Workspace pages need a session; without one, sign in and come back here. */
const RequireSession: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { user } = useSession();
  const location = useLocation();
  if (user === undefined) return <FullScreenLoader />;
  if (user === null) return <Navigate to={paths.signIn()} replace state={{ from: location.pathname + location.search }} />;
  return <>{children}</>;
};

const FirstProject: React.FC = () => {
  const { projectsReady, projects } = useWorkspace();
  if (!projectsReady) return <FullScreenLoader label="Loading your workspace" />;
  return <Navigate to={paths.overview(projects[0].slug)} replace />;
};

const Home: React.FC = () => {
  const { user } = useSession();
  if (user === undefined) return <FullScreenLoader />;
  if (user === null) return <LandingPage />;
  return (
    <WorkspaceProvider>
      <FirstProject />
    </WorkspaceProvider>
  );
};

const AuthRoute: React.FC<{ mode: Mode }> = ({ mode }) => {
  const { user, meta, signIn } = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as ReturnState)?.from;
  // Signed-in visitors skip the forms (email links still work while signed in).
  if (user && (mode === 'login' || mode === 'register' || mode === 'forgot')) return <Navigate to={from || paths.home()} replace />;
  const onAuthenticated = (u: AuthUser) => {
    signIn(u);
    navigate(from || paths.home(), { replace: true });
  };
  return <AuthView key={mode} mode={mode} meta={meta} onAuthenticated={onAuthenticated} />;
};

export function App() {
  return (
    <Suspense fallback={<FullScreenLoader />}>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/signin" element={<AuthRoute mode="login" />} />
        <Route path="/register" element={<AuthRoute mode="register" />} />
        <Route path="/forgot-password" element={<AuthRoute mode="forgot" />} />
        <Route path="/reset-password" element={<AuthRoute mode="reset" />} />
        <Route path="/verify-email" element={<AuthRoute mode="verify" />} />
        <Route
          path="/p/:slug"
          element={
            <RequireSession>
              <WorkspaceProvider>
                <WorkspaceLayout />
              </WorkspaceProvider>
            </RequireSession>
          }
        >
          <Route index element={<Navigate to="overview" replace />} />
          <Route path="overview" element={<OverviewPage />} />
          <Route path="endpoints" element={<EndpointsPage />} />
          <Route path="knowledge" element={<KnowledgePage />} />
          <Route path="run" element={<RunAgentPage />} />
          <Route path="runs" element={<RunsPage />} />
          <Route path="runs/:runId" element={<RunsPage />} />
          <Route path="runs/:runId/:testCode" element={<RunsPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  );
}

export default App;
