import React, { useId, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { ArrowRight, BookOpen, FileCode2, Keyboard, LayoutGrid, ListChecks, LogOut, Moon, Play, Search, Sun } from 'lucide-react';
import { Dialog } from './Overlay';
import { useWorkspace } from '../state/workspace';
import { useTheme } from '../lib/theme';
import { paths } from '../lib/paths';
import { runLabel } from './ui';

export interface PaletteItem {
  id: string;
  group: string;
  label: string;
  /** Extra words that should match but are not shown. */
  keywords?: string;
  hint?: string;
  icon: React.ReactNode;
  perform: () => void;
}

/** Every query word must appear; matches at the start of the label rank first. */
export function filterItems(items: PaletteItem[], query: string): PaletteItem[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return items;
  return items
    .map((item) => {
      const hay = `${item.label} ${item.keywords || ''} ${item.group}`.toLowerCase();
      if (!words.every((w) => hay.includes(w))) return null;
      const label = item.label.toLowerCase();
      const score = (label.startsWith(words[0]) ? 0 : label.includes(words[0]) ? 1 : 2) + label.length / 1000;
      return { item, score };
    })
    .filter((x): x is { item: PaletteItem; score: number } => x !== null)
    .sort((a, b) => a.score - b.score)
    .map((x) => x.item);
}

/** Wrap the parts of `text` that match a query word in <mark>. */
export function highlight(text: string, query: string): React.ReactNode {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return text;
  const pattern = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi');
  return text.split(pattern).map((part, i) => (i % 2 === 1 ? <mark key={i}>{part}</mark> : part));
}

interface Props {
  onClose: () => void;
  onShowShortcuts: () => void;
  onSignOut: () => void;
}

export const CommandPalette: React.FC<Props> = ({ onClose, onShowShortcuts, onSignOut }) => {
  const { project, endpoints, runs } = useWorkspace();
  const { resolved, toggle } = useTheme();
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const titleId = useId();

  const items = useMemo<PaletteItem[]>(() => {
    if (!project) return [];
    const slug = project.slug;
    const go = (to: string) => () => navigate(to);
    const icon = (C: typeof Search) => <C size={16} strokeWidth={1.5} />;
    return [
      { id: 'p-overview', group: 'Go to', label: 'Overview', hint: 'G O', icon: icon(LayoutGrid), perform: go(paths.overview(slug)) },
      { id: 'p-endpoints', group: 'Go to', label: 'Endpoints', hint: 'G E', icon: icon(FileCode2), perform: go(paths.endpoints(slug)) },
      { id: 'p-knowledge', group: 'Go to', label: 'Knowledge', hint: 'G K', icon: icon(BookOpen), perform: go(paths.knowledge(slug)) },
      { id: 'p-run', group: 'Go to', label: 'Run agent', hint: 'G A', icon: icon(Play), perform: go(paths.runAgent(slug)) },
      { id: 'p-runs', group: 'Go to', label: 'Runs', hint: 'G R', icon: icon(ListChecks), perform: go(paths.runs(slug)) },
      ...(endpoints.length > 1
        ? [
            {
              id: 'e-all',
              group: 'Run the agent on',
              label: 'The whole API',
              keywords: 'all endpoints test everything',
              hint: `${endpoints.length} endpoints`,
              icon: icon(Play),
              perform: go(paths.runWholeApi(slug)),
            },
          ]
        : []),
      ...endpoints.map((ep) => ({
        id: `e-${ep.id}`,
        group: 'Run the agent on',
        label: `${ep.method} ${ep.path}`,
        keywords: `${ep.summary || ''} test endpoint`,
        icon: icon(Play),
        perform: go(paths.runAgent(slug, ep.id)),
      })),
      ...runs.slice(0, 20).map((r) => ({
        id: `r-${r.id}`,
        group: 'Open run',
        label: r.summary_metrics?.scope ? `${runLabel(r)} · ${r.run_uuid}` : r.run_uuid,
        keywords: `${r.pass_rate_pct}% passed ${r.failed_tests + r.error_tests} failing`,
        hint: `${r.pass_rate_pct}%`,
        icon: icon(ArrowRight),
        perform: go(paths.run(slug, r.run_uuid)),
      })),
      {
        id: 'a-theme',
        group: 'Actions',
        label: resolved === 'dark' ? 'Switch to light theme' : 'Switch to dark theme',
        keywords: 'theme appearance mode',
        icon: icon(resolved === 'dark' ? Sun : Moon),
        perform: toggle,
      },
      { id: 'a-keys', group: 'Actions', label: 'Keyboard shortcuts', hint: '?', icon: icon(Keyboard), perform: onShowShortcuts },
      { id: 'a-signout', group: 'Actions', label: 'Sign out', icon: icon(LogOut), perform: onSignOut },
    ];
  }, [project, endpoints, runs, resolved, toggle, navigate, onShowShortcuts, onSignOut]);

  const results = useMemo(() => filterItems(items, query), [items, query]);
  const current = Math.min(active, Math.max(results.length - 1, 0));

  const run = (item: PaletteItem | undefined) => {
    if (!item) return;
    onClose();
    item.perform();
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const step = e.key === 'ArrowDown' ? 1 : -1;
      const next = (current + step + results.length) % Math.max(results.length, 1);
      setActive(next);
      document.getElementById(`${listId}-${next}`)?.scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Enter') {
      e.preventDefault();
      run(results[current]);
    }
  };

  let lastGroup = '';
  return (
    <Dialog labelledBy={titleId} onClose={onClose} placement="top" className="palette" initialFocus={input}>
      <h2 id={titleId} className="sr-only">
        Search and jump to
      </h2>
      <div className="palette-search">
        <Search size={16} strokeWidth={1.5} aria-hidden="true" />
        <input
          ref={input}
          role="combobox"
          aria-expanded="true"
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={results.length ? `${listId}-${current}` : undefined}
          placeholder="Search pages, endpoints and runs"
          value={query}
          onChange={(e) => {
            setQuery(e.target.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
        />
        <kbd>Esc</kbd>
      </div>
      <ul id={listId} role="listbox" aria-label="Results" className="palette-list">
        {results.length === 0 && <li className="palette-empty">Nothing matches “{query}”</li>}
        {results.map((item, i) => {
          const header = item.group !== lastGroup ? item.group : null;
          lastGroup = item.group;
          return (
            <React.Fragment key={item.id}>
              {header && (
                <li role="presentation" className="palette-group">
                  {header}
                </li>
              )}
              <li
                id={`${listId}-${i}`}
                role="option"
                aria-selected={i === current}
                className={`palette-item${i === current ? ' active' : ''}`}
                onMouseMove={() => setActive(i)}
                onClick={() => run(item)}
              >
                {item.icon}
                <span className={item.group === 'Run the agent on' || item.group === 'Open run' ? 'mono' : ''}>
                  {highlight(item.label, query)}
                </span>
                {item.hint && <span className="palette-hint">{item.hint}</span>}
              </li>
            </React.Fragment>
          );
        })}
      </ul>
      <div className="palette-foot" aria-hidden="true">
        <span>
          <kbd>↑</kbd>
          <kbd>↓</kbd> to move
        </span>
        <span>
          <kbd>Enter</kbd> to open
        </span>
      </div>
    </Dialog>
  );
};
