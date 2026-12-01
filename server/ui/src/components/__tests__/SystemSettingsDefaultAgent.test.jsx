import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';

import SystemSettings from '../SystemSettings.jsx';
import { OmnideckHostProvider } from '../../features/app/OmnideckHost.jsx';
import { AppSettingsProvider, useAppSettings } from '../../features/app/AppSettings.jsx';

const providersHook = { providers: [] };
vi.mock('../../contexts/AppData.jsx', () => ({
    useAppData: () => ({ providersHook, refreshFeatures: vi.fn() }),
}));

const PROFILES = [
    { id: 'omnideck', name: 'General' },
    { id: 'research_agent', name: 'Research Agent' },
];

// Stands in for the part of the app that picks the agent for a new chat.
function NewChatAgent() {
    const { defaultProfileId } = useAppSettings();
    return <output data-testid="new-chat-agent">{defaultProfileId}</output>;
}

function stubServer({ saveSucceeds }) {
    let saved = 'omnideck';
    vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
        if (url === '/api/settings' && init.method === 'PUT') {
            if (!saveSucceeds) return { ok: false, json: async () => ({ error: 'nope' }) };
            saved = JSON.parse(init.body).default_agent ?? saved;
        }
        if (url === '/api/profiles') return { ok: true, json: async () => PROFILES };
        return { ok: true, json: async () => ({ setup_complete: true, default_agent: saved }) };
    }));
}

async function chooseDefaultAgent(name) {
    const user = userEvent.setup();
    render(
        <OmnideckHostProvider host={null}>
            <AppSettingsProvider>
                <SystemSettings />
                <NewChatAgent />
            </AppSettingsProvider>
        </OmnideckHostProvider>,
    );
    await waitFor(() => expect(screen.getByTestId('new-chat-agent')).toHaveTextContent('omnideck'));
    await user.click(await screen.findByTestId('default-agent-select'));
    await user.click(await screen.findByRole('option', { name }));
}

afterEach(() => vi.unstubAllGlobals());

it('uses a newly saved default agent for new chats without a reload', async () => {
    stubServer({ saveSucceeds: true });

    await chooseDefaultAgent('Research Agent');

    await waitFor(() => expect(screen.getByTestId('new-chat-agent')).toHaveTextContent('research_agent'));
});

it('keeps the previous default for new chats when the save is refused', async () => {
    stubServer({ saveSucceeds: false });

    await chooseDefaultAgent('Research Agent');

    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/api/settings', expect.objectContaining({ method: 'PUT' })));
    expect(screen.getByTestId('new-chat-agent')).toHaveTextContent('omnideck');
});
