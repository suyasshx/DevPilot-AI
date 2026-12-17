import { useEffect, useRef } from 'react';

/**
 * Keyboard shortcuts. A binding is a single key ("?", "j", "Escape"), a modifier combo
 * ("mod+k", where mod is Cmd on macOS and Ctrl elsewhere) or a two-key sequence ("g r").
 * Shortcuts never fire while the user is typing in a field, except Escape and mod combos.
 */
export type HotkeyMap = Record<string, (e: KeyboardEvent) => void>;

const SEQUENCE_TIMEOUT_MS = 1000;

export function isTypingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  const tag = target.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || target.isContentEditable;
}

export const isMac = () => typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform);

/** Normalise an event to the binding syntax above (without sequences). */
export function eventToKey(e: KeyboardEvent): string {
  const key = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  if (e.metaKey || e.ctrlKey) return `mod+${key}`;
  return e.key === '?' ? '?' : key;
}

export function useHotkeys(map: HotkeyMap, enabled = true): void {
  const mapRef = useRef(map);
  mapRef.current = map;
  const pending = useRef<{ key: string; at: number } | null>(null);

  useEffect(() => {
    if (!enabled) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return;
      const key = eventToKey(e);
      const typing = isTypingTarget(e.target);
      if (typing && key !== 'Escape' && !key.startsWith('mod+')) return;
      if (e.altKey) return;

      const now = Date.now();
      const bindings = mapRef.current;
      if (pending.current && now - pending.current.at < SEQUENCE_TIMEOUT_MS) {
        const seq = `${pending.current.key} ${key}`;
        pending.current = null;
        if (bindings[seq]) {
          e.preventDefault();
          bindings[seq](e);
          return;
        }
      }
      if (Object.keys(bindings).some((b) => b.startsWith(`${key} `))) {
        pending.current = { key, at: now };
        return;
      }
      if (bindings[key]) {
        e.preventDefault();
        bindings[key](e);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [enabled]);
}
