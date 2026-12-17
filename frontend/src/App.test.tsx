import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { App } from './App';
import { SessionProvider } from './state/session';
import { ThemeProvider } from './lib/theme';
import { ToastProvider } from './lib/toast';

vi.mock('./services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./services/api')>();
  return {
    ...actual,
    getMeta: vi.fn().mockResolvedValue({ demo_mode: true, demo_target_base_url: null, registration_open: true }),
    auth: { ...actual.auth, me: vi.fn().mockResolvedValue(null) },
  };
});

const renderAt = (path: string) =>
  render(
    <MemoryRouter initialEntries={[path]}>
      <ThemeProvider>
        <ToastProvider>
          <SessionProvider>
            <App />
          </SessionProvider>
        </ToastProvider>
      </ThemeProvider>
    </MemoryRouter>
  );

describe('routing', () => {
  it('shows the landing page to signed-out visitors', async () => {
    renderAt('/');
    expect(await screen.findByRole('heading', { level: 1, name: 'Test your API against its own contract' })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /open the demo/i }).length).toBeGreaterThan(0);
  });

  it('sends a signed-out deep link to sign in', async () => {
    renderAt('/p/demo-e-commerce-api/runs/run-ebd3f915f563/TC-GET-USERS-002');
    expect(await screen.findByRole('heading', { level: 1, name: 'Sign in' })).toBeInTheDocument();
  });

  it('shows a not-found page for unknown addresses', async () => {
    renderAt('/nowhere');
    expect(await screen.findByRole('heading', { name: 'Nothing at this address' })).toBeInTheDocument();
  });
});
