import React from 'react';
import { NavLink, useLocation, useNavigate } from 'react-router';
import { LayoutGrid, FileCode2, BookOpen, Play, ListChecks, Plus, LogOut, CircleUser, Search, Sun, Moon } from 'lucide-react';
import { Brand } from './Brand';
import { useWorkspace } from '../state/workspace';
import { useTheme } from '../lib/theme';
import { isMac } from '../lib/hotkeys';
import { paths } from '../lib/paths';

export const NAV_ITEMS = [
  { section: 'overview', label: 'Overview', icon: LayoutGrid, keys: 'G O', to: paths.overview },
  { section: 'endpoints', label: 'Endpoints', icon: FileCode2, keys: 'G E', to: paths.endpoints },
  { section: 'knowledge', label: 'Knowledge', icon: BookOpen, keys: 'G K', to: paths.knowledge },
  { section: 'run', label: 'Run agent', icon: Play, keys: 'G A', to: (slug: string) => paths.runAgent(slug) },
  { section: 'runs', label: 'Runs', icon: ListChecks, keys: 'G R', to: paths.runs },
];

interface SidebarProps {
  username?: string;
  onNewProject: () => void;
  onOpenAccount: () => void;
  onOpenPalette: () => void;
  onSignOut: () => void;
  onNavigate?: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({ username, onNewProject, onOpenAccount, onOpenPalette, onSignOut, onNavigate }) => {
  const { projects, project } = useWorkspace();
  const { resolved, toggle } = useTheme();
  const navigate = useNavigate();
  const { pathname } = useLocation();

  const switchProject = (slug: string) => {
    // Keep the same page when switching projects (runs/123 → runs).
    const section = pathname.split('/')[3] || 'overview';
    navigate(`${paths.project(slug)}/${section}`);
    onNavigate?.();
  };

  return (
    <aside className="sidebar" id="app-sidebar" aria-label="Sidebar">
      <div className="sidebar-section">
        <Brand />
      </div>

      <div className="sidebar-section">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
          <label htmlFor="select-project-dropdown" className="section-label">
            Project
          </label>
          <button id="btn-new-project-open" onClick={onNewProject} className="btn btn-ghost btn-sm" title="New project">
            <Plus size={14} strokeWidth={1.5} />
            New
          </button>
        </div>
        <select
          id="select-project-dropdown"
          className="select"
          value={project?.slug || ''}
          onChange={(e) => switchProject(e.target.value)}
        >
          {projects.map((p) => (
            <option key={p.id} value={p.slug}>
              {p.name}
            </option>
          ))}
        </select>
        <button type="button" className="search-trigger" onClick={onOpenPalette} id="btn-open-palette">
          <Search size={14} strokeWidth={1.5} />
          <span>Search or jump to</span>
          <kbd>{isMac() ? '⌘' : 'Ctrl'} K</kbd>
        </button>
      </div>

      <nav className="nav" aria-label="Main">
        {project &&
          NAV_ITEMS.map(({ section, label, icon: Icon, keys, to }) => (
            <NavLink
              key={section}
              id={`nav-${section === 'endpoints' ? 'specs' : section === 'run' ? 'workflow' : section}`}
              to={to(project.slug)}
              className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}
              onClick={onNavigate}
            >
              <Icon size={16} strokeWidth={1.5} />
              <span>{label}</span>
              <span className="nav-keys" aria-hidden="true">
                {keys}
              </span>
            </NavLink>
          ))}
      </nav>

      <div className="sidebar-section sidebar-foot">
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
        <button
          type="button"
          id="btn-toggle-theme"
          className="btn btn-ghost btn-icon btn-sm"
          onClick={toggle}
          aria-label={resolved === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
          title={resolved === 'dark' ? 'Light theme' : 'Dark theme'}
        >
          {resolved === 'dark' ? <Sun size={16} strokeWidth={1.5} /> : <Moon size={16} strokeWidth={1.5} />}
        </button>
        <button id="btn-logout" type="button" onClick={onSignOut} className="btn btn-ghost btn-icon btn-sm" aria-label="Sign out" title="Sign out">
          <LogOut size={16} strokeWidth={1.5} />
        </button>
      </div>
    </aside>
  );
};
