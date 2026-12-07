import { createRef } from 'react';
import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import TextArea from '../TextArea.jsx';

let contentHeight = 0;

beforeEach(() => {
    contentHeight = 0;
    Object.defineProperty(HTMLTextAreaElement.prototype, 'scrollHeight', { configurable: true, get: () => contentHeight });
});

afterEach(() => {
    delete HTMLTextAreaElement.prototype.scrollHeight;
});

const box = () => screen.getByRole('textbox', { name: 'Notes' });

it('grows with its text until the max height, then scrolls', () => {
    contentHeight = 60;
    const { rerender } = render(<TextArea aria-label="Notes" value="a" onChange={() => {}} maxHeight={100} />);
    expect(box().style.height).toBe('60px');
    expect(box().style.overflowY).toBe('hidden');

    contentHeight = 300;
    rerender(<TextArea aria-label="Notes" value="a lot" onChange={() => {}} maxHeight={100} />);
    expect(box().style.height).toBe('100px');
    expect(box().style.overflowY).toBe('auto');
});

it('keeps the min height and reports when it grows past it', () => {
    const onGrownChange = vi.fn();
    contentHeight = 20;
    const { rerender } = render(<TextArea aria-label="Notes" value="" onChange={() => {}} minHeight={44} maxHeight={172} onGrownChange={onGrownChange} />);
    expect(box().style.height).toBe('44px');
    expect(onGrownChange).toHaveBeenLastCalledWith(false);

    contentHeight = 90;
    rerender(<TextArea aria-label="Notes" value="line\nline" onChange={() => {}} minHeight={44} maxHeight={172} onGrownChange={onGrownChange} />);
    expect(onGrownChange).toHaveBeenLastCalledWith(true);
});

it('clears its height when growing is off', () => {
    contentHeight = 90;
    const { rerender } = render(<TextArea aria-label="Notes" value="a" onChange={() => {}} maxHeight={172} />);
    rerender(<TextArea aria-label="Notes" value="a" onChange={() => {}} maxHeight={172} grow={false} />);
    expect(box().style.height).toBe('');
    expect(box().style.overflowY).toBe('auto');
});

it('passes its ref to the text box', () => {
    const ref = createRef();
    render(<TextArea ref={ref} aria-label="Notes" value="" onChange={() => {}} maxHeight={100} />);
    expect(ref.current).toBe(box());
});
