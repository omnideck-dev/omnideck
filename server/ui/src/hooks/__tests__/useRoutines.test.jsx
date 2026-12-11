import { act, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import useRoutines from '../useRoutines';

const NEXT_RUN = '2027-01-01T09:00:00+00:00';

const json = (body) => Promise.resolve({ ok: true, json: () => Promise.resolve(body) });

describe('useRoutines pause and resume', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('drops the next run time as soon as a routine is paused', async () => {
        vi.stubGlobal('fetch', vi.fn((url) => {
            if (url === '/api/routines') {
                return json({ routines: [{ id: 'r1', status: 'active', next_run_at: NEXT_RUN }] });
            }
            if (url === '/api/routines/r1/pause') return json({ status: 'paused' });
            return json({ running_routine_ids: [] });
        }));
        const { result } = renderHook(() => useRoutines(true));
        await waitFor(() => expect(result.current.routines).toHaveLength(1));

        await act(() => result.current.pauseRoutine('r1'));

        expect(result.current.routines[0]).toMatchObject({ status: 'paused', next_run_at: null });
    });

    it('shows the next run time from the resume reply without waiting for a poll', async () => {
        const fetchMock = vi.fn((url) => {
            if (url === '/api/routines') {
                return json({ routines: [{ id: 'r1', status: 'paused', next_run_at: null }] });
            }
            if (url === '/api/routines/r1/resume') {
                return json({ status: 'active', next_run_at: NEXT_RUN });
            }
            return json({ running_routine_ids: [] });
        });
        vi.stubGlobal('fetch', fetchMock);
        const { result } = renderHook(() => useRoutines(true));
        await waitFor(() => expect(result.current.routines).toHaveLength(1));
        const listCalls = () => fetchMock.mock.calls.filter(([url]) => url === '/api/routines').length;
        const callsBeforeResume = listCalls();

        await act(() => result.current.resumeRoutine('r1'));

        expect(result.current.routines[0]).toMatchObject({ status: 'active', next_run_at: NEXT_RUN });
        expect(listCalls()).toBe(callsBeforeResume);
    });
});
