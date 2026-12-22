import { render } from '@testing-library/react';
import { useEffect } from 'react';
import { describe, it, expect, vi } from 'vitest';
import useLatestRef from '../useLatestRef.js';

function Harness({ value, onEffect }) {
    const ref = useLatestRef(value);
    useEffect(() => {
        onEffect(ref, ref.current);
    });
    return null;
}

describe('useLatestRef', () => {
    it('gives effects the value from the latest render', () => {
        const onEffect = vi.fn();
        const { rerender } = render(<Harness value="first" onEffect={onEffect} />);
        rerender(<Harness value="second" onEffect={onEffect} />);
        expect(onEffect.mock.calls.map(([, current]) => current)).toEqual(['first', 'second']);
    });

    it('keeps the same ref object across renders', () => {
        const onEffect = vi.fn();
        const { rerender } = render(<Harness value={1} onEffect={onEffect} />);
        rerender(<Harness value={2} onEffect={onEffect} />);
        const [[firstRef], [secondRef]] = onEffect.mock.calls;
        expect(secondRef).toBe(firstRef);
        expect(secondRef.current).toBe(2);
    });
});
