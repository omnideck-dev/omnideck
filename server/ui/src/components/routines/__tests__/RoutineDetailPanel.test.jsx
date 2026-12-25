import { render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import RoutineDetailPanel from '../RoutineDetailPanel.jsx';

function renderPanel(routine) {
    render(
        <RoutineDetailPanel
            routine={routine}
            detail={{ runs: [], tasks: [] }}
            isLoading={false}
            onDeleteRoutine={vi.fn()}
            onDeleteRun={vi.fn()}
            onPauseRoutine={vi.fn()}
            onResumeRoutine={vi.fn()}
            onTriggerRoutine={vi.fn()}
        />,
    );
}

const ANNUAL = {
    id: 'g1', description: 'New year greeting', status: 'active', is_running: false,
    cron: '0 0 1 1 *', timezone: 'UTC', next_run_at: '2027-01-01T00:00:00+00:00',
};

beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-09-07T17:00:00Z'));
});

afterEach(() => { vi.useRealTimers(); });

test('shows the next run the server computed, not a daily guess from the clock time', () => {
    renderPanel(ANNUAL);
    expect(screen.getByText('Next: in 115d')).toBeInTheDocument();
    expect(screen.queryByText(/in \d+h/)).not.toBeInTheDocument();
});

test('shows the exact next run in the routine timezone on hover', () => {
    renderPanel(ANNUAL);
    const title = screen.getByText('Next: in 115d').getAttribute('title');
    expect(title).toMatch(/2027/);
    expect(title).toMatch(/UTC/);
});

test('hides the next run when the server reports none', () => {
    renderPanel({ ...ANNUAL, status: 'paused', next_run_at: null });
    expect(screen.getByText('UTC')).toBeInTheDocument();
    expect(screen.queryByText(/^Next:/)).not.toBeInTheDocument();
});
