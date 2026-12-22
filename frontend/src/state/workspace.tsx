import React, { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react';
import { useLocation, useMatch } from 'react-router';
import { api } from '../services/api';
import { ApiEndpoint, ApiSpecification, KnowledgeDocument, Project, TestRun } from '../types/api';

interface Workspace {
  /** False until the project list has loaded. */
  projectsReady: boolean;
  projects: Project[];
  project: Project | null;
  specs: ApiSpecification[];
  endpoints: ApiEndpoint[];
  documents: KnowledgeDocument[];
  runs: TestRun[];
  /** True until the first load of the current project's data finishes. */
  loading: boolean;
  refresh: () => Promise<void>;
  addProject: (p: Project) => void;
}

const WorkspaceContext = createContext<Workspace | null>(null);

/** Projects for the signed-in user, and the data of the project named by the URL (/p/:slug/...). */
export const WorkspaceProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const slug = useMatch('/p/:slug/*')?.params.slug;
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [specs, setSpecs] = useState<ApiSpecification[]>([]);
  const [endpoints, setEndpoints] = useState<ApiEndpoint[]>([]);
  const [documents, setDocuments] = useState<KnowledgeDocument[]>([]);
  const [runs, setRuns] = useState<TestRun[]>([]);
  const [loadedFor, setLoadedFor] = useState<string | null>(null);
  const { pathname } = useLocation();

  useEffect(() => {
    let cancelled = false;
    (async () => {
      let list = await api.getProjects();
      if (list.length === 0) list = [await api.createProject('My API project', 'Upload an OpenAPI contract to start testing.')];
      if (!cancelled) setProjects(list);
    })().catch((err) => console.error('Failed to load projects', err));
    return () => {
      cancelled = true;
    };
  }, []);

  const project = useMemo(
    () => (projects ? projects.find((p) => p.slug === slug) ?? null : null),
    [projects, slug]
  );

  const requestId = useRef(0);
  const refresh = useCallback(async () => {
    if (!project) return;
    const id = ++requestId.current;
    const [s, e, d, r] = await Promise.all([
      api.getSpecs(project.id).catch(() => []),
      api.getEndpoints(project.id).catch(() => []),
      api.getDocuments(project.id).catch(() => []),
      api.getRuns(project.id).catch(() => ({ total: 0, items: [] as TestRun[] })),
    ]);
    if (id !== requestId.current) return; // a newer refresh (or project switch) won
    setSpecs(s);
    setEndpoints(e);
    setDocuments(d);
    setRuns(r.items || []);
    setLoadedFor(project.id);
  }, [project]);

  // Reload whenever the page changes, so runs started elsewhere show up wherever you go.
  const section = pathname.split('/').slice(0, 4).join('/');
  useEffect(() => {
    refresh();
  }, [refresh, section]);

  // While a run is going (started here, by the demo, or in another tab), keep the lists current.
  const active = runs.some((r) => r.status === 'queued' || r.status === 'running');
  useEffect(() => {
    if (!active) return;
    const timer = window.setTimeout(refresh, 2000);
    return () => window.clearTimeout(timer);
  }, [active, refresh, runs]);

  const addProject = useCallback((p: Project) => setProjects((all) => [...(all || []), p]), []);

  const value = useMemo<Workspace>(
    () => ({
      projectsReady: projects !== null,
      projects: projects || [],
      project,
      specs,
      endpoints,
      documents,
      runs,
      loading: !project || loadedFor !== project.id,
      refresh,
      addProject,
    }),
    [projects, project, specs, endpoints, documents, runs, loadedFor, refresh, addProject]
  );

  return <WorkspaceContext.Provider value={value}>{children}</WorkspaceContext.Provider>;
};

export function useWorkspace(): Workspace {
  const ctx = useContext(WorkspaceContext);
  if (!ctx) throw new Error('useWorkspace must be used inside WorkspaceProvider');
  return ctx;
}
