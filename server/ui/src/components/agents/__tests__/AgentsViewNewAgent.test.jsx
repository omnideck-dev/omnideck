import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import { AppDataProvider } from '../../../contexts/AppData.jsx';
import { ToastProvider } from '../../ToastProvider.jsx';
import AgentsView from '../AgentsView.jsx';

let draftResponse;

function reply(body, ok = true) {
    return Promise.resolve({ ok, status: ok ? 200 : 500, json: async () => body });
}

beforeEach(() => {
    vi.stubGlobal('fetch', vi.fn((url) => {
        if (url === '/api/profile-draft') return draftResponse;
        if (url === '/api/features') return reply({});
        if (url === '/api/providers/catalog') return reply({ providers: [] });
        return reply([]);
    }));
});

afterEach(() => vi.unstubAllGlobals());

const renderView = () => render(
    <AppDataProvider>
        <ToastProvider>
            <AgentsView />
        </ToastProvider>
    </AppDataProvider>,
);

test('New agent opens the settings the server gives a new agent', async () => {
    draftResponse = reply({
        id: 'draft1', name: 'Server Draft', description: '', icon: 'bi-robot', enabled: true,
        system_prompt: '', provider: '', model: '', skills: [], tool_categories: [],
        browser_profile_id: null, allow_spawn: false, allow_load_skills: true, compaction_threshold: 0.75,
    });
    renderView();

    fireEvent.click(await screen.findByTestId('agents-new'));

    expect(await screen.findByRole('textbox', { name: 'Name' })).toHaveValue('Server Draft');
    expect(screen.getByLabelText('Delegate tasks to other agents')).not.toBeChecked();
});

test('New agent stays on the list when the server cannot give a draft', async () => {
    draftResponse = reply({ error: 'boom' }, false);
    renderView();

    fireEvent.click(await screen.findByTestId('agents-new'));

    expect(await screen.findByText('Could not start a new agent')).toBeInTheDocument();
    expect(screen.queryByTestId('agent-detail')).not.toBeInTheDocument();
});
