import React, { useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/** Skip controls that are hidden (display:none, closed <details>…). Falls back to "visible"
 *  where the browser API is missing, e.g. in jsdom. */
const isVisible = (n: HTMLElement) => (typeof n.checkVisibility === 'function' ? n.checkVisibility() : true);

/** Keep Tab inside `container`, close on Escape, and give focus back to the opener on unmount. */
export function useFocusTrap(container: React.RefObject<HTMLElement | null>, onEscape: () => void, initialFocus?: React.RefObject<HTMLElement | null>) {
  const escape = useRef(onEscape);
  escape.current = onEscape;

  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    const el = container.current;
    (initialFocus?.current ?? el?.querySelector<HTMLElement>(FOCUSABLE) ?? el)?.focus();

    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        escape.current();
        return;
      }
      if (e.key !== 'Tab' || !el) return;
      const items = Array.from(el.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(isVisible);
      if (items.length === 0) return;
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    document.addEventListener('keydown', onKeyDown, true);
    const { overflow } = document.body.style;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKeyDown, true);
      document.body.style.overflow = overflow;
      // Hand focus back only if it is still ours (inside this panel, or nowhere). If another
      // dialog opened in the meantime, it owns focus now.
      const active = document.activeElement;
      const stillOurs = !active || active === document.body || (el?.contains(active) ?? false);
      if (stillOurs && opener && document.contains(opener)) opener.focus();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

interface DialogProps {
  labelledBy: string;
  onClose: () => void;
  children: React.ReactNode;
  className?: string;
  initialFocus?: React.RefObject<HTMLElement | null>;
  /** Where the panel sits: centred dialog, top-aligned (palette), or a sheet from either side. */
  placement?: 'center' | 'top' | 'right' | 'left';
}

export const Dialog: React.FC<DialogProps> = ({ labelledBy, onClose, children, className = '', initialFocus, placement = 'center' }) => {
  const panel = useRef<HTMLDivElement>(null);
  useFocusTrap(panel, onClose, initialFocus);
  return createPortal(
    <div className={`overlay overlay-${placement}`} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={panel} className={`overlay-panel ${className}`} role="dialog" aria-modal="true" aria-labelledby={labelledBy} tabIndex={-1}>
        {children}
      </div>
    </div>,
    document.body
  );
};
