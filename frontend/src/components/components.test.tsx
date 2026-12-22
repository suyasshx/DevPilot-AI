import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { StatusCodes, RunCells } from './ui';
import { JsonView } from './JsonView';
import { explain } from './TestInspector';
import { filterItems, highlight, PaletteItem } from './CommandPalette';
import { violations } from '../lib/evidence';
import { result, SCHEMA_EVIDENCE } from '../test/fixtures';

describe('StatusCodes (expected → actual)', () => {
  it('shows both codes when the API broke the contract', () => {
    const { container } = render(<StatusCodes result={result()} />);
    expect(container).toHaveTextContent('422→201');
    expect(container.querySelector('.codes')).toHaveClass('mismatch');
  });

  it('marks a right status code with a broken body as a schema failure', () => {
    render(<StatusCodes result={result({ response_status_code: 200, assertion_evidence: SCHEMA_EVIDENCE })} />);
    expect(screen.getByText('schema')).toBeInTheDocument();
  });

  it('shows just the code when the test passed', () => {
    const { container } = render(
      <StatusCodes result={result({ status: 'passed', response_status_code: 422, assertion_evidence: ['Status code check PASSED: Received HTTP 422 (expected 422)'] })} />
    );
    expect(container).toHaveTextContent(/^422$/);
  });
});

describe('RunCells', () => {
  it('draws one cell per test, coloured by outcome', () => {
    const { container } = render(<RunCells run={{ total_tests: 6, passed_tests: 3, failed_tests: 2, error_tests: 1 }} />);
    expect(container.querySelectorAll('.cell')).toHaveLength(6);
    expect(container.querySelectorAll('.cell.fail')).toHaveLength(2);
    expect(screen.getByLabelText('3 passed, 2 failed, 1 errors')).toBeInTheDocument();
  });
});

describe('JsonView', () => {
  it('marks the fields named by a failed schema check, with the reason', () => {
    const body = { items: [{ price: '9.99' }, { price: 3 }, { price: '4.50' }] };
    render(<JsonView value={body} marks={violations({ assertion_evidence: SCHEMA_EVIDENCE })} label="Response body" />);
    const region = screen.getByRole('region', { name: 'Response body' });
    const marked = region.querySelectorAll('.j-line.marked');
    expect(marked).toHaveLength(2);
    expect(within(marked[0] as HTMLElement).getByText('expected number, got str')).toBeInTheDocument();
  });
});

describe('explain', () => {
  it('names both codes for a status mismatch', () => {
    expect(explain(result())).toBe('The contract expects 422 for this request. The API answered 201.');
  });
  it('calls out a schema failure behind a correct status', () => {
    expect(explain(result({ response_status_code: 200, assertion_evidence: SCHEMA_EVIDENCE }))).toMatch(/breaks the documented schema/);
  });
});

describe('command palette search', () => {
  const item = (label: string, group = 'Go to', keywords = ''): PaletteItem => ({
    id: label,
    label,
    group,
    keywords,
    icon: null,
    perform: () => {},
  });
  const items = [item('Overview'), item('Runs'), item('POST /orders', 'Run the agent on', 'create order'), item('run-abc123', 'Open run')];

  it('needs every word to match, and ranks prefix matches first', () => {
    expect(filterItems(items, 'run').map((i) => i.label)).toEqual(['Runs', 'run-abc123', 'POST /orders']);
    expect(filterItems(items, 'post orders').map((i) => i.label)).toEqual(['POST /orders']);
    expect(filterItems(items, 'create')).toHaveLength(1);
    expect(filterItems(items, '')).toHaveLength(4);
  });

  it('highlights the matched text', () => {
    const { container } = render(<span>{highlight('POST /orders', 'ord')}</span>);
    expect(container.querySelector('mark')).toHaveTextContent('ord');
  });
});

describe('explain, for answers that need more than "expected X"', () => {
  it('distinguishes a refused valid request from an allowed alternative', () => {
    const refused = result({ response_status_code: 422, assertion_evidence: ['Status code check FAILED: Received HTTP 422 (expected 201)'] });
    expect(explain(refused)).toBe('The contract says this request is valid. The API refused it with 422.');
    const alternative = result({
      status: 'passed',
      failure_category: 'none',
      response_status_code: 400,
      assertion_evidence: ['Status code check PASSED: Received HTTP 400 (expected 422); the contract also allows 400 here'],
    });
    expect(explain(alternative)).toContain('also allows');
  });
});
