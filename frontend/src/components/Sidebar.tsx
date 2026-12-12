import React from 'react';
import { LayoutGrid, FileCode2, BookOpen, Play, ListChecks, Plus, LogOut, CircleUser } from 'lucide-react';
import { Project } from '../types/api';

interface SidebarProps {
  currentTab: string;
  setCurrentTab: (tab: string) => void;
  projects: Project[];
  selectedProject: Project | null;
  onSelectProject: (p: Project) => void;
  onOpenNewProjectModal: () => void;
  username?: string;
  onLogout?: () => void;
  onOpenAccount?: () => void;
}

export const NAV_ITEMS = [
  { id: 'overview', label: 'Overview', icon: LayoutGrid },
  { id: 'specs', label: 'Endpoints', icon: FileCode2 },
  { id: 'knowledge', label: 'Knowledge', icon: BookOpen },
  { id: 'workflow', label: 'Run agent', icon: Play },
  { id: 'runs', label: 'Runs', icon: ListChecks },
];

export const Sidebar: React.FC<SidebarProps> = ({
  currentTab,
  setCurrentTab,
  projects,
  selectedProject,
  onSelectProject,
  onOpenNewProjectModal,
  username,
  onLogout,
  onOpenAccount,
}) => (
  <aside className="sidebar" id="app-sidebar">
    <div className="sidebar-section">
      <div className="brand">
        <ListChecks size={18} strokeWidth={2} />
        <span>DevPilot AI</span>
      </div>
    </div>

    <div className="sidebar-section">
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
        <label htmlFor="select-project-dropdown" className="section-label">
          Project
        </label>
        <button
          id="btn-new-project-open"
          onClick={onOpenNewProjectModal}
          className="btn btn-ghost btn-sm"
          title="New project"
        >
          <Plus size={14} />
          New
        </button>
      </div>
      <select
        id="select-project-dropdown"
        className="select"
        value={selectedProject?.id || ''}
        onChange={(e) => {
          const p = projects.find((item) => item.id === e.target.value);
          if (p) onSelectProject(p);
        }}
      >
        {projects.map((p) => (
          <option key={p.id} value={p.id}>
            {p.name}
          </option>
        ))}
        {projects.length === 0 && <option value="">No projects yet</option>}
      </select>
    </div>

    <nav className="nav" aria-label="Main">
      {NAV_ITEMS.map(({ id, label, icon: Icon }) => (
        <button
          key={id}
          id={`nav-${id}`}
          className={`nav-item${currentTab === id ? ' active' : ''}`}
          aria-current={currentTab === id ? 'page' : undefined}
          onClick={() => setCurrentTab(id)}
        >
          <Icon size={16} strokeWidth={1.5} />
          <span>{label}</span>
        </button>
      ))}
    </nav>

    {onLogout && (
      <div className="sidebar-section" style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
        <button
          id="btn-open-account"
          type="button"
          title="Account"
          onClick={onOpenAccount}
          className="btn btn-ghost btn-sm"
          style={{ flex: 1, minWidth: 0, justifyContent: 'flex-start' }}
        >
          <CircleUser size={16} strokeWidth={1.5} style={{ flexShrink: 0 }} />
          <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>{username}</span>
        </button>
        <button id="btn-logout" type="button" onClick={onLogout} className="btn btn-ghost btn-sm" title="Sign out">
          <LogOut size={14} strokeWidth={1.5} />
          Sign out
        </button>
      </div>
    )}
  </aside>
);
