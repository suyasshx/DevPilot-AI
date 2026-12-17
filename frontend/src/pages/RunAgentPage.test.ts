import { describe, expect, it } from 'vitest';
import { splitLog, stageOf, STAGES } from './RunAgentPage';

describe('agent log playback', () => {
  it('splits tagged log lines', () => {
    expect(splitLog('[RAG] Querying vector knowledge for POST /orders...')).toEqual({ tag: 'rag', msg: 'Querying vector knowledge for POST /orders...' });
    expect(splitLog('plain line')).toEqual({ tag: '', msg: 'plain line' });
  });

  it('maps each real log tag to its pipeline stage', () => {
    const recorded = ['[DISCOVERY] Fetching contract', '[RAG] Querying', '[GENERATION] Synthesizing', '[VALIDATION] Checking', '[EXECUTION] Executing', '[EVALUATION] Classifying', '[PERSISTENCE] Finalized'];
    expect(recorded.map(stageOf)).toEqual([0, 1, 2, 3, 4, 5, 5]);
    expect(stageOf('[UNKNOWN] x')).toBe(-1);
    expect(STAGES).toHaveLength(6);
  });
});
