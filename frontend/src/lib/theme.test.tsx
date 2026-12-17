import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ThemeProvider, resolveTheme, useTheme } from './theme';

function Toggle() {
  const { resolved, toggle } = useTheme();
  return <button onClick={toggle}>{resolved}</button>;
}

describe('theme', () => {
  it('follows the system unless the user chose', () => {
    expect(resolveTheme('system', true)).toBe('light');
    expect(resolveTheme('system', false)).toBe('dark');
    expect(resolveTheme('light', false)).toBe('light');
  });

  it('toggles, applies to <html> and remembers the choice', async () => {
    render(
      <ThemeProvider>
        <Toggle />
      </ThemeProvider>
    );
    expect(document.documentElement.dataset.theme).toBe('dark');
    await userEvent.click(screen.getByRole('button', { name: 'dark' }));
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(localStorage.getItem('devpilot.theme')).toBe('light');
  });
});
