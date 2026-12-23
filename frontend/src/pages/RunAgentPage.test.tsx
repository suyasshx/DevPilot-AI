import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router';
import RunAgentPage from './RunAgentPage';
import { ToastProvider } from '../lib/toast';
import { api } from '../services/api';
import { StreamEvent } from '../lib/sse';

const endpoints = [
  { id: 'e1', method: 'POST', path: '/orders' },
  { id: 'e2', method: 'GET', path: '/products' },
];
vi.mock('../state/workspace', () => ({
  useWorkspace: () => ({ project: { id: 'p1', slug: 'shop' }, endpoints, loading: false, refresh: vi.fn() }),
}));
vi.mock('../state/session', () => ({ useSession: () => ({ meta: { demo_mode: false } }) }));

const open = (search = '') =>
  render(
    <MemoryRouter initialEntries={[`/p/shop/run${search}`]}>
      <ToastProvider>
        <RunAgentPage />
      </ToastProvider>
    </MemoryRouter>
  );

describe('Run agent page', () => {
  let send: (e: StreamEvent) => void;
  let finish: (status: string) => void;

  beforeEach(() => {
    vi.restoreAllMocks();
    vi.spyOn(api, 'startRun').mockResolvedValue({ id: 'r1', run_uuid: 'run-1', status: 'queued', endpoints: 2 });
    vi.spyOn(api, 'followRun').mockImplementation((_p, _r, onEvent) => {
      send = onEvent;
      return new Promise((resolve) => (finish = resolve));
    });
  });

  it('tests the whole API and shows results as they arrive', async () => {
    vi.spyOn(api, 'getRunDetail').mockResolvedValue({
      run_uuid: 'run-1', total_tests: 1, passed_tests: 0, failed_tests: 1, error_tests: 0,
      summary_metrics: { coverage: { tested: 9, total: 10, broken: 1, percent: 90 } },
    } as never);
    open();
    expect(screen.getByRole('button', { name: 'Run agent' })).toBeDisabled(); // nothing chosen yet
    await userEvent.click(screen.getByRole('button', { name: /whole api/i }));
    await userEvent.click(screen.getByLabelText(/read only/i));
    await userEvent.click(screen.getByRole('button', { name: 'Run agent' }));
    expect(api.startRun).toHaveBeenCalledWith('p1', expect.objectContaining({ endpoint_ids: undefined, read_only: true }));

    await waitFor(() => expect(api.followRun).toHaveBeenCalled());
    send({ type: 'endpoint', data: { index: 2, count: 2, method: 'POST', path: '/orders' } });
    send({ type: 'log', data: { message: '[COVERAGE] Added 14 tests' } });
    send({ type: 'result', data: { test_id_code: 'T', status: 'failed' } });
    expect(await screen.findByText('1 test finished, 1 failing')).toBeInTheDocument();
    expect(screen.getByText('Endpoint 2 of 2')).toBeInTheDocument();
    expect(screen.getByText('Add tests for unchecked rules').closest('li')).toHaveAttribute('aria-current', 'step');

    send({ type: 'completed', data: {} });
    finish('completed');
    expect(await screen.findByText('1 failing test')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /see results/i })).toHaveAttribute('href', '/p/shop/runs/run-1');
  });

  it('can stop a run', async () => {
    const cancel = vi.spyOn(api, 'cancelRun').mockResolvedValue({ id: 'r1', run_uuid: 'run-1', status: 'cancelled', endpoints: 0 });
    open('?endpoint=e1');
    await userEvent.click(screen.getByRole('button', { name: 'Run agent' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Stop the run' }));
    expect(cancel).toHaveBeenCalledWith('p1', 'r1');
    send({ type: 'cancelled', data: {} });
    finish('cancelled');
    expect(await screen.findByText(/the run was stopped/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Run agent' })).toBeEnabled();
  });

  it('says why a run could not start', async () => {
    vi.spyOn(api, 'startRun').mockRejectedValue(new Error('This project already has runs in progress.'));
    open('?endpoint=e1');
    await userEvent.click(screen.getByRole('button', { name: 'Run agent' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('already has runs in progress');
  });
});
