import { renderHook, act } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import useStreamStall from '../useStreamStall.js';

const OPTS = { delayMs: 1000, checkMs: 400 };

function renderStall(activityKey, active) {
    return renderHook((props) => useStreamStall(props.activityKey, props.active, OPTS), {
        initialProps: { activityKey, active },
    });
}

beforeEach(() => {
    vi.useFakeTimers();
});

afterEach(() => {
    vi.useRealTimers();
});

describe('useStreamStall', () => {
    it('reports a stall after the delay elapses with no new output', () => {
        const { result } = renderStall('0:0', true);
        expect(result.current).toBe(false);
        act(() => { vi.advanceTimersByTime(1200); });
        expect(result.current).toBe(true);
    });

    it('does not stall while output keeps advancing', () => {
        const { result, rerender } = renderStall('0:0', true);
        // New output arrives just before each stall would fire.
        for (let i = 1; i <= 4; i += 1) {
            act(() => { vi.advanceTimersByTime(800); });
            rerender({ activityKey: `0:${i * 10}`, active: true });
        }
        expect(result.current).toBe(false);
    });

    it('clears a stall once new output arrives', () => {
        const { result, rerender } = renderStall('0:0', true);
        act(() => { vi.advanceTimersByTime(1200); });
        expect(result.current).toBe(true);
        rerender({ activityKey: '1:5', active: true });
        expect(result.current).toBe(false);
    });

    it('never stalls when inactive', () => {
        const { result } = renderStall('0:0', false);
        act(() => { vi.advanceTimersByTime(5000); });
        expect(result.current).toBe(false);
    });

    it('does not fire an immediate stall when streaming resumes', () => {
        const { result, rerender } = renderStall('0:0', false);
        // Time passes while idle, then a new turn starts streaming.
        act(() => { vi.advanceTimersByTime(5000); });
        rerender({ activityKey: '0:0', active: true });
        act(() => { vi.advanceTimersByTime(500); });
        expect(result.current).toBe(false);
        act(() => { vi.advanceTimersByTime(700); });
        expect(result.current).toBe(true);
    });
});
