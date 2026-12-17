import React, { useEffect, useMemo, useRef } from 'react';
import { PathPart, Violation, samePath } from '../lib/evidence';

interface Line {
  depth: number;
  parts: React.ReactNode[];
  marked: boolean;
  note?: string;
}

function token(value: unknown): React.ReactNode {
  if (typeof value === 'string') return <span className="j-str">{JSON.stringify(value)}</span>;
  if (typeof value === 'number') return <span className="j-num">{String(value)}</span>;
  return <span className="j-lit">{String(value)}</span>;
}

function toLines(root: unknown, marks: Violation[]): Line[] {
  const lines: Line[] = [];
  const noteFor = (path: PathPart[]) => marks.find((m) => samePath(m.path, path))?.message;

  const walk = (value: unknown, path: PathPart[], depth: number, key: string | null, comma: boolean, inherited: boolean) => {
    const note = noteFor(path);
    const marked = inherited || note !== undefined;
    const label = key === null ? [] : [<span key="k" className="j-key">{JSON.stringify(key)}</span>, ': '];
    const tail = comma ? ',' : '';
    if (value !== null && typeof value === 'object') {
      const isArray = Array.isArray(value);
      const entries = isArray ? (value as unknown[]).map((v, i) => [i, v] as const) : Object.entries(value as object);
      const [open, close] = isArray ? ['[', ']'] : ['{', '}'];
      if (entries.length === 0) {
        lines.push({ depth, parts: [...label, `${open}${close}${tail}`], marked, note });
        return;
      }
      lines.push({ depth, parts: [...label, open], marked, note });
      entries.forEach(([k, v], i) =>
        walk(v, [...path, k], depth + 1, isArray ? null : String(k), i < entries.length - 1, marked)
      );
      lines.push({ depth, parts: [`${close}${tail}`], marked });
      return;
    }
    lines.push({ depth, parts: [...label, token(value), tail], marked, note });
  };

  walk(root, [], 0, null, false, false);
  return lines;
}

/** Read-only JSON with line numbers, syntax colours, and the fields that broke the schema marked. */
export const JsonView: React.FC<{ value: unknown; marks?: Violation[]; label: string }> = ({ value, marks = [], label }) => {
  const lines = useMemo(() => toLines(value, marks), [value, marks]);
  const box = useRef<HTMLDivElement>(null);

  // Bring the first marked line into view inside the box (without scrolling the page).
  useEffect(() => {
    const el = box.current;
    const hit = el?.querySelector<HTMLElement>('.j-line.marked');
    if (el && hit) el.scrollTop = Math.max(0, hit.offsetTop - el.clientHeight / 3);
  }, [lines]);

  return (
    <div ref={box} className="json" role="region" aria-label={label} tabIndex={0}>
      <ol>
        {lines.map((line, i) => (
          <li key={i} className={`j-line${line.marked ? ' marked' : ''}`}>
            <span className="j-code" style={{ paddingLeft: line.depth * 16 }}>
              {line.parts}
            </span>
            {line.note && <span className="j-note">{line.note.replace(/\s*\(.*\)\s*$/, '')}</span>}
          </li>
        ))}
      </ol>
    </div>
  );
};
