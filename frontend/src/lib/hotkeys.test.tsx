import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useHotkeys } from './hotkeys';

function Harness({ map }: { map: Record<string, () => void> }) {
  useHotkeys(map);
  return <input aria-label="field" />;
}

describe('useHotkeys', () => {
  it('runs two-key sequences like "g r"', async () => {
    const goRuns = vi.fn();
    render(<Harness map={{ 'g r': goRuns }} />);
    await userEvent.keyboard('gr');
    expect(goRuns).toHaveBeenCalledOnce();
  });

  it('runs single keys and modifier combos', async () => {
    const help = vi.fn();
    const palette = vi.fn();
    render(<Harness map={{ '?': help, 'mod+k': palette }} />);
    await userEvent.keyboard('?');
    await userEvent.keyboard('{Control>}k{/Control}');
    expect(help).toHaveBeenCalledOnce();
    expect(palette).toHaveBeenCalledOnce();
  });

  it('ignores plain keys while typing in a field, but not mod combos', async () => {
    const next = vi.fn();
    const palette = vi.fn();
    render(<Harness map={{ j: next, 'mod+k': palette }} />);
    await userEvent.click(screen.getByLabelText('field'));
    await userEvent.keyboard('j{Control>}k{/Control}');
    expect(next).not.toHaveBeenCalled();
    expect(palette).toHaveBeenCalledOnce();
  });
});
