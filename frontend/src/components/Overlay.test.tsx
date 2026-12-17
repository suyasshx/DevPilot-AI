import { useState } from 'react';
import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Dialog } from './Overlay';

function Harness() {
  const [a, setA] = useState(false);
  const [b, setB] = useState(false);
  return (
    <>
      <button onClick={() => setA(true)}>open A</button>
      {a && (
        <Dialog labelledBy="a-title" onClose={() => setA(false)}>
          <h2 id="a-title">A</h2>
          <button>first in A</button>
          <button>last in A</button>
        </Dialog>
      )}
      {b && (
        <Dialog labelledBy="b-title" onClose={() => setB(false)}>
          <h2 id="b-title">B</h2>
          <input aria-label="search in B" />
        </Dialog>
      )}
      <button onClick={() => { setB(true); setA(false); }}>swap</button>
    </>
  );
}

describe('Dialog focus handling', () => {
  it('moves focus in, keeps Tab inside, and returns focus on Escape', async () => {
    render(<Harness />);
    const opener = screen.getByRole('button', { name: 'open A' });
    await userEvent.click(opener);
    expect(screen.getByRole('button', { name: 'first in A' })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('button', { name: 'last in A' })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole('button', { name: 'first in A' })).toHaveFocus(); // wrapped, not escaped
    await userEvent.keyboard('{Escape}');
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it('never pulls focus out of a dialog that opened while another was closing', async () => {
    render(<Harness />);
    await userEvent.click(screen.getByRole('button', { name: 'open A' }));
    // Open B and close A in the same update, as happens with Esc then Ctrl+K.
    screen.getByRole('button', { name: 'swap' }).click();
    const search = await screen.findByLabelText('search in B');
    expect(search).toHaveFocus();
  });
});
