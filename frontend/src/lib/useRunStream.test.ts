import { describe, expect, it } from 'vitest';
import { applyEvent, EMPTY, splitLog, stageOf, STAGES } from './useRunStream';
import { StreamEvent } from './sse';

const play = (events: StreamEvent[]) => events.reduce(applyEvent, EMPTY);
const log = (message: string): StreamEvent => ({ type: 'log', data: { message } });

describe('agent log', () => {
  it('splits tagged log lines', () => {
    expect(splitLog('[RAG] Found 5 related rules')).toEqual({ tag: 'rag', msg: 'Found 5 related rules' });
    expect(splitLog('plain line')).toEqual({ tag: '', msg: 'plain line' });
  });

  it('maps every tag the backend writes to its pipeline stage', () => {
    const tags = ['DISCOVERY', 'RAG', 'GENERATION', 'VALIDATION', 'SELF-REPAIR', 'COVERAGE', 'SETUP', 'EXECUTION', 'EVALUATION'];
    expect(tags.map((t) => stageOf(`[${t}] x`))).toEqual([0, 1, 2, 3, 3, 4, 5, 5, 6]);
    expect(stageOf('[ENDPOINT] x')).toBe(-1);
  });
});

describe('following a run', () => {
  it('collects lines and results and moves through the stages', () => {
    const run = play([
      { type: 'endpoint', data: { index: 1, count: 2, method: 'GET', path: '/a' } },
      log('[DISCOVERY] x'),
      log('[EXECUTION] x'),
      { type: 'result', data: { test_id_code: 'T1', status: 'failed' } },
    ]);
    expect(run).toMatchObject({ status: 'running', stage: 5, lines: ['[DISCOVERY] x', '[EXECUTION] x'] });
    expect(run.results).toHaveLength(1);
  });

  it('stays on a stage during set-up and starts over with the next endpoint', () => {
    const first = play([log('[EVALUATION] x'), log('[ENDPOINT] 2 of 2: GET /b')]);
    expect(first.stage).toBe(6);
    const next = applyEvent(first, { type: 'endpoint', data: { index: 2, count: 2, method: 'GET', path: '/b' } });
    expect(next).toMatchObject({ stage: 0, endpoint: { index: 2 } });
  });

  it('ends completed, failed or cancelled, and ignores unknown events', () => {
    expect(play([log('[RAG] x'), { type: 'completed', data: {} }])).toMatchObject({ status: 'completed', stage: STAGES.length });
    expect(play([log('[RAG] x'), { type: 'failed', data: {} }])).toMatchObject({ status: 'failed', stage: 1 });
    expect(play([{ type: 'cancelled', data: {} }]).status).toBe('cancelled');
    expect(applyEvent(EMPTY, { type: 'timeout', data: {} })).toBe(EMPTY);
  });
});
