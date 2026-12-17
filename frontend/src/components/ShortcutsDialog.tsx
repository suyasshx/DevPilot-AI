import React, { useId } from 'react';
import { X } from 'lucide-react';
import { Dialog } from './Overlay';
import { isMac } from '../lib/hotkeys';

const mod = () => (isMac() ? '⌘' : 'Ctrl');

const GROUPS: { title: string; rows: [string[], string][] }[] = [
  {
    title: 'Anywhere',
    rows: [
      [[mod(), 'K'], 'Search and jump to anything'],
      [['/'], 'Search'],
      [['?'], 'Show these shortcuts'],
    ],
  },
  {
    title: 'Go to',
    rows: [
      [['G', 'O'], 'Overview'],
      [['G', 'E'], 'Endpoints'],
      [['G', 'K'], 'Knowledge'],
      [['G', 'A'], 'Run agent'],
      [['G', 'R'], 'Runs'],
    ],
  },
  {
    title: 'Runs',
    rows: [
      [['J'], 'Next test'],
      [['K'], 'Previous test'],
      [['Enter'], 'Inspect the selected test'],
      [['Esc'], 'Close the inspector'],
    ],
  },
];

export const ShortcutsDialog: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const titleId = useId();
  return (
    <Dialog labelledBy={titleId} onClose={onClose} className="modal">
      <div className="modal-head">
        <h2 id={titleId}>Keyboard shortcuts</h2>
        <button type="button" className="btn btn-ghost btn-icon" aria-label="Close" onClick={onClose}>
          <X size={18} strokeWidth={1.5} />
        </button>
      </div>
      <div className="shortcuts">
        {GROUPS.map((g) => (
          <section key={g.title}>
            <h3 className="section-label">{g.title}</h3>
            <dl>
              {g.rows.map(([keys, label]) => (
                <div key={label}>
                  <dt>{label}</dt>
                  <dd>
                    {keys.map((k, i) => (
                      <React.Fragment key={k}>
                        {i > 0 && keys[0] === 'G' && <span className="muted"> then </span>}
                        <kbd>{k}</kbd>
                      </React.Fragment>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Dialog>
  );
};
