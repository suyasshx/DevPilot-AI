import { describe, expect, it, vi } from 'vitest';
import { createSseParser, readEvents, StreamEvent } from './sse';
import { eventStream } from '../services/replay';

describe('server-sent events', () => {
  it('puts events back together however the chunks were split', () => {
    const wire = 'event: log\ndata: {"message":"a\\n\\nb"}\n\n: ping\n\nevent: completed\ndata: {}\n\n';
    const expected = [
      { type: 'log', data: { message: 'a\n\nb' } },
      { type: 'completed', data: {} },
    ];
    for (const size of [1, 3, 7, wire.length]) {
      const seen: StreamEvent[] = [];
      const parse = createSseParser((e) => seen.push(e));
      for (let i = 0; i < wire.length; i += size) parse(wire.slice(i, i + size));
      expect(seen).toEqual(expected);
    }
  });

  it('skips broken data and keeps going', () => {
    const seen: StreamEvent[] = [];
    createSseParser((e) => seen.push(e))('data: {oops\r\n\r\ndata: 1\r\n\r\n');
    expect(seen).toEqual([{ type: 'message', data: 1 }]);
  });

  it('plays a recording back in order, with characters outside ASCII intact', async () => {
    vi.useFakeTimers();
    const seen: string[] = [];
    const reading = readEvents(new Response(eventStream([['log', { message: 'naïve → ok' }], ['completed', {}]])), (e) => seen.push(e.data.message ?? e.type));
    await vi.runAllTimersAsync();
    await reading;
    vi.useRealTimers();
    expect(seen).toEqual(['naïve → ok', 'completed']);
  });
});
