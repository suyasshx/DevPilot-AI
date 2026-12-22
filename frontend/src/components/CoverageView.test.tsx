import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { CoverageView } from './CoverageView';
import { EndpointCoverage } from '../types/api';
import { sampleCells, Tone } from './ui';

const endpoint = (path: string, broken: number): EndpointCoverage => ({
  method: 'GET',
  path,
  total: 3,
  tested: 2,
  broken,
  percent: 66.7,
  rules: [
    { id: 'status:200', label: 'returns 200', group: 'status', state: 'tested' },
    { id: 'query.limit:maximum', label: 'limit is at most 50', group: 'input', state: broken ? 'broken' : 'tested' },
    { id: 'status:403', label: 'returns 403', group: 'status', state: 'untested', reason: "the contract doesn't say what triggers it" },
  ],
});

describe('CoverageView', () => {
  it('opens the endpoint with broken rules first and says why a rule was not tested', async () => {
    render(<CoverageView endpoints={[endpoint('/fine', 0), endpoint('/bad', 1)]} />);
    const [first, second] = screen.getAllByRole('button');
    expect(first).toHaveAccessibleName(/\/bad.*2 of 3 tested, 1 broken/);
    expect(first).toHaveAttribute('aria-expanded', 'true');
    const invalid = screen.getByRole('region', { name: 'Invalid input' });
    expect(within(invalid).getByText('limit is at most 50')).toHaveTextContent('Broken: limit is at most 50');
    expect(screen.getByText(/Not tested: the contract doesn't say/)).toBeInTheDocument();

    await userEvent.click(second);
    expect(first).toHaveAttribute('aria-expanded', 'false');
    expect(second).toHaveAttribute('aria-expanded', 'true');
  });
});

describe('sampleCells', () => {
  const cells = (pass: number, fail: number, warn = 0): Tone[] => [...Array(pass).fill('pass'), ...Array(fail).fill('fail'), ...Array(warn).fill('warn')];
  it('never hides a kind of failure in a large run', () => {
    const shown = sampleCells(cells(300, 1, 2), 40);
    expect(shown).toHaveLength(40);
    expect(shown).toContain('fail');
    expect(shown).toContain('warn');
    expect(sampleCells(cells(3, 1), 40)).toHaveLength(4);
  });
});
