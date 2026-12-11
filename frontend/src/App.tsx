import React, { useState, useEffect } from 'react';
import { Sidebar } from './components/Sidebar';
import { OverviewView } from './components/OverviewView';
import { SpecsView } from './components/SpecsView';
import { KnowledgeView } from './components/KnowledgeView';
import { WorkflowLaunchView } from './components/WorkflowLaunchView';
import { RunsView } from './components/RunsView';
import { ProjectModal } from './components/ProjectModal';
import { AuthView } from './components/AuthView';
import { AccountModal } from './components/AccountModal';
import { DemoBanner } from './components/DemoBanner';
import { api, auth, AuthUser, getMeta, PublicMeta, UNAUTHORIZED_EVENT } from './services/api';
import { Project, ApiSpecification, ApiEndpoint, KnowledgeDocument, TestRun } from './types/api';

export function App() {
  // undefined = still checking the stored session, null = signed out
  const [user, setUser] = useState<AuthUser | null | undefined>(undefined);
  const [meta, setMeta] = useState<PublicMeta | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [selectedProject, setSelectedProject] = useState<Project | null>(null);
  const [currentTab, setCurrentTab] = useState<string>('overview');
  const [isNewProjectModalOpen, setIsNewProjectModalOpen] = useState(false);
  const [isAccountModalOpen, setIsAccountModalOpen] = useState(false);

  // Project Artifacts State
  const [specs, setSpecs] = useState<ApiSpecification[]>([]);
  const [endpoints, setEndpoints] = useState<ApiEndpoint[]>([]);
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [runs, setRuns] = useState<TestRun[]>([]);

  // Cross-Tab Selections
  const [workflowEndpoint, setWorkflowEndpoint] = useState<ApiEndpoint | null>(null);
  const [targetRunId, setTargetRunId] = useState<string | null>(null);

  const resetWorkspace = () => {
    setProjects([]);
    setSelectedProject(null);
    setSpecs([]);
    setEndpoints([]);
    setDocuments([]);
    setRuns([]);
    setWorkflowEndpoint(null);
    setTargetRunId(null);
    setCurrentTab('overview');
  };

  // Restore an existing session, and drop back to the sign-in screen whenever the API says 401.
  useEffect(() => {
    getMeta().then(setMeta);
    // Password-reset / email-confirmation links always open the sign-in screen.
    const isAccountLink = ['/reset-password', '/verify-email'].includes(window.location.pathname);
    if (isAccountLink) {
      setUser(null);
    } else {
      auth.me().then(setUser).catch(() => setUser(null));
    }
    const onUnauthorized = () => {
      resetWorkspace();
      setUser(null);
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onUnauthorized);
  }, []);

  const handleLogout = () => {
    auth.logout();
    resetWorkspace();
    setUser(null);
  };

  // Load projects once signed in
  useEffect(() => {
    if (user) loadProjects();
  }, [user]);

  const loadProjects = async () => {
    try {
      const projs = await api.getProjects();
      setProjects(projs);
      if (projs.length > 0 && !selectedProject) {
        setSelectedProject(projs[0]);
      } else if (projs.length === 0) {
        // Auto-initialize a default project so the user has an immediate workspace
        const initial = await api.createProject('My API Project', 'Universal API Testing Workspace');
        setProjects([initial]);
        setSelectedProject(initial);
      }
    } catch (err) {
      console.error('Failed to load projects:', err);
    }
  };

  // Reload artifacts when the selected project or the page changes, so new runs,
  // specs and documents show up wherever you navigate.
  useEffect(() => {
    if (!selectedProject) return;
    refreshProjectData(selectedProject.id);
  }, [selectedProject, currentTab]);

  const refreshProjectData = async (projectId: string) => {
    try {
      const [specList, epList, docList, runList] = await Promise.all([
        api.getSpecs(projectId).catch(() => []),
        api.getEndpoints(projectId).catch(() => []),
        api.getDocuments(projectId).catch(() => []),
        api.getRuns(projectId).catch(() => ({ total: 0, items: [] })),
      ]);

      setSpecs(specList);
      setEndpoints(epList);
      setDocuments(docList);
      setRuns(runList.items || []);
    } catch (err) {
      console.error('Failed to refresh project data:', err);
    }
  };

  const handleEndpointSelectForTest = (ep: ApiEndpoint) => {
    setWorkflowEndpoint(ep);
    setCurrentTab('workflow');
  };

  const handleRunFinished = (runId: string) => {
    if (selectedProject) {
      refreshProjectData(selectedProject.id);
    }
    setTargetRunId(runId);
    setCurrentTab('runs');
  };

  if (user === null) {
    return <AuthView onAuthenticated={setUser} meta={meta} />;
  }

  if (!selectedProject) {
    return (
      <div style={{ height: '100vh', display: 'flex', alignItems: 'center', justifyContent: 'center', background: 'var(--bg-base)' }}>
        <div style={{ textAlign: 'center', color: 'var(--text-secondary)' }}>
          <div className="animate-spin" style={{ width: '32px', height: '32px', border: '3px solid var(--accent-cyan)', borderTopColor: 'transparent', borderRadius: '50%', margin: '0 auto 16px' }} />
          <div>Loading DevPilot AI Platform...</div>
        </div>
      </div>
    );
  }

  return (
    <div className="app-container" id="app-root">
      {/* Sidebar Navigation */}
      <Sidebar
        currentTab={currentTab}
        setCurrentTab={setCurrentTab}
        projects={projects}
        selectedProject={selectedProject}
        onSelectProject={(p) => {
          setSelectedProject(p);
          setWorkflowEndpoint(null);
          setTargetRunId(null);
        }}
        onOpenNewProjectModal={() => setIsNewProjectModalOpen(true)}
        username={user?.username}
        onLogout={handleLogout}
        onOpenAccount={() => setIsAccountModalOpen(true)}
      />

      {/* Main Content Area */}
      <main className="main-content" id="main-content-viewport">
        {user?.is_demo && <DemoBanner onNavigate={setCurrentTab} />}
        {currentTab === 'overview' && (
          <OverviewView
            project={selectedProject}
            specs={specs}
            endpoints={endpoints}
            documents={documents}
            runs={runs}
            onNavigate={setCurrentTab}
          />
        )}

        {currentTab === 'specs' && (
          <SpecsView
            project={selectedProject}
            specs={specs}
            endpoints={endpoints}
            onSpecUploaded={() => refreshProjectData(selectedProject.id)}
            onSelectEndpointForTest={handleEndpointSelectForTest}
          />
        )}

        {currentTab === 'knowledge' && (
          <KnowledgeView
            project={selectedProject}
            documents={documents}
            onDocumentAdded={() => refreshProjectData(selectedProject.id)}
          />
        )}

        {currentTab === 'workflow' && (
          <WorkflowLaunchView
            project={selectedProject}
            endpoints={endpoints}
            selectedEndpoint={workflowEndpoint}
            onSelectEndpoint={setWorkflowEndpoint}
            onRunFinished={handleRunFinished}
            defaultTargetBaseUrl={meta?.demo_mode ? meta.demo_target_base_url : null}
          />
        )}

        {currentTab === 'runs' && (
          <RunsView
            project={selectedProject}
            runs={runs}
            initialRunId={targetRunId}
            onRefreshRuns={() => refreshProjectData(selectedProject.id)}
          />
        )}
      </main>

      {user && (
        <AccountModal
          isOpen={isAccountModalOpen}
          user={user}
          onClose={() => setIsAccountModalOpen(false)}
          onSignedOutEverywhere={() => {
            setIsAccountModalOpen(false);
            resetWorkspace();
            setUser(null);
          }}
        />
      )}

      {/* New Project Modal */}
      <ProjectModal
        isOpen={isNewProjectModalOpen}
        onClose={() => setIsNewProjectModalOpen(false)}
        onProjectCreated={(newProj) => {
          setProjects((prev) => [...prev, newProj]);
          setSelectedProject(newProj);
        }}
      />
    </div>
  );
}

export default App;
