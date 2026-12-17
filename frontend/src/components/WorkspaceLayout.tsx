import React, { Suspense, useCallback, useEffect, useId, useState } from 'react';
import { Navigate, Outlet, useLocation, useNavigate } from 'react-router';
import { Menu, Search } from 'lucide-react';
import { Sidebar } from './Sidebar';
import { Brand } from './Brand';
import { DemoBanner } from './DemoBanner';
import { CommandPalette } from './CommandPalette';
import { ShortcutsDialog } from './ShortcutsDialog';
import { ProjectModal } from './ProjectModal';
import { AccountModal } from './AccountModal';
import { Dialog } from './Overlay';
import { PageSkeleton } from './Skeleton';
import { useWorkspace } from '../state/workspace';
import { useSession } from '../state/session';
import { useHotkeys } from '../lib/hotkeys';
import { useMediaQuery } from '../lib/useMediaQuery';
import { paths } from '../lib/paths';

type Overlay = 'palette' | 'shortcuts' | 'project' | 'account' | 'menu' | null;

export const WorkspaceLayout: React.FC = () => {
  const { user, signOut } = useSession();
  const { projectsReady, projects, project, addProject } = useWorkspace();
  const [overlay, setOverlay] = useState<Overlay>(null);
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const menuTitle = useId();
  const close = useCallback(() => setOverlay(null), []);
  const compact = useMediaQuery('(max-width: 760px)');

  const handleSignOut = useCallback(() => {
    signOut();
    navigate(paths.home());
  }, [signOut, navigate]);

  const go = (section: (slug: string) => string) => () => project && navigate(section(project.slug));
  useHotkeys(
    {
      'mod+k': () => setOverlay((o) => (o === 'palette' ? null : 'palette')),
      '/': () => setOverlay('palette'),
      '?': () => setOverlay('shortcuts'),
      'g o': go(paths.overview),
      'g e': go(paths.endpoints),
      'g k': go(paths.knowledge),
      'g a': go((slug) => paths.runAgent(slug)),
      'g r': go(paths.runs),
    },
    overlay === null || overlay === 'palette'
  );

  // Move focus to the page heading after navigation, so screen readers announce the new page.
  const section = pathname.split('/').slice(0, 4).join('/');
  useEffect(() => {
    document.querySelector<HTMLElement>('main h1')?.focus({ preventScroll: true });
  }, [section]);

  if (projectsReady && !project && projects.length > 0) {
    return <Navigate to={paths.overview(projects[0].slug)} replace />;
  }

  const sidebarProps = {
    username: user?.username,
    onNewProject: () => setOverlay('project'),
    onOpenAccount: () => setOverlay('account'),
    onOpenPalette: () => setOverlay('palette'),
    onSignOut: handleSignOut,
  };

  return (
    <div className="app-container" id="app-root">
      <a href="#main-content-viewport" className="skip-link">
        Skip to content
      </a>
      {!compact && <Sidebar {...sidebarProps} />}

      {compact && (
      <header className="topbar">
        <button type="button" className="btn btn-ghost btn-icon" aria-label="Open menu" onClick={() => setOverlay('menu')}>
          <Menu size={18} strokeWidth={1.5} />
        </button>
        <Brand size={18} />
        <button type="button" className="btn btn-ghost btn-icon" aria-label="Search" onClick={() => setOverlay('palette')}>
          <Search size={18} strokeWidth={1.5} />
        </button>
      </header>
      )}

      <main className="main-content" id="main-content-viewport" tabIndex={-1}>
        <div className="main-inner">
          {user?.is_demo && project && <DemoBanner slug={project.slug} />}
          {project ? (
            <Suspense fallback={<PageSkeleton />}>
              <div key={section}>
                <Outlet />
              </div>
            </Suspense>
          ) : (
            <PageSkeleton />
          )}
        </div>
      </main>

      {overlay === 'menu' && compact && (
        <Dialog labelledBy={menuTitle} onClose={close} placement="left" className="sheet">
          <h2 id={menuTitle} className="sr-only">
            Menu
          </h2>
          <Sidebar {...sidebarProps} onNavigate={close} />
        </Dialog>
      )}
      {overlay === 'palette' && (
        <CommandPalette onClose={close} onShowShortcuts={() => setOverlay('shortcuts')} onSignOut={handleSignOut} />
      )}
      {overlay === 'shortcuts' && <ShortcutsDialog onClose={close} />}
      <ProjectModal
        isOpen={overlay === 'project'}
        onClose={close}
        onProjectCreated={(p) => {
          addProject(p);
          navigate(paths.overview(p.slug));
        }}
      />
      {user && (
        <AccountModal
          isOpen={overlay === 'account'}
          user={user}
          onClose={close}
          onSignedOutEverywhere={() => {
            close();
            handleSignOut();
          }}
        />
      )}
    </div>
  );
};
