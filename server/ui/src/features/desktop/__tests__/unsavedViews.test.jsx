import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import App from '../../../App.jsx';
import { invalidateModelCache } from '../../../components/ModelPicker.jsx';
import { ToastProvider } from '../../../components/ToastProvider.jsx';
import { AppDataProvider } from '../../../contexts/AppData.jsx';
import { ThemeProvider } from '../../../contexts/Theme.jsx';

const REPLIES = {
    '/api/settings': {
        setup_complete: true,
        default_agent: 'planner',
        vision_provider: 'ollama',
        vision_model: 'llava',
        vision_think: false,
        vision_options: {},
    },
    '/api/profiles': [{ id: 'planner', name: 'Planner', description: '', enabled: true }],
    '/api/providers': { providers: [{ name: 'ollama', label: 'Ollama' }] },
    '/api/models': {
        models: [{ name: 'llava', supports_images: true, request_format: 'ollama', inference_controls: ['num_predict'] }],
    },
    '/api/skills': [],
    '/api/conversations/sessions': [],
    '/api/conversations/archived': [],
    '/api/conversations/folders': [],
};

const maxOutput = () => screen.findByRole('spinbutton', { name: 'Vision max output' });
const description = () => screen.getByRole('textbox', { name: /Description/ });
const tab = (name) => screen.getByRole('tab', { name });
const closeTab = (user, name) => user.click(screen.getByRole('button', { name: `Close ${name} tab` }));
const openAgents = (user) => user.click(screen.getByTestId('sidebar-nav-agents'));

async function openApp() {
    render(<ThemeProvider><ToastProvider><AppDataProvider><App /></AppDataProvider></ToastProvider></ThemeProvider>);
    await screen.findByTestId('sidebar-settings');
    return userEvent.setup();
}

async function editVision(user) {
    await user.click(screen.getByTestId('sidebar-settings'));
    await user.click(await screen.findByRole('tab', { name: 'System' }));
    await user.click(await screen.findByTestId('vision-advanced-toggle'));
    await user.type(await maxOutput(), '4096');
}

async function editPlanner(user) {
    await openAgents(user);
    await user.click(await within(screen.getByTestId('agents-view')).findByText('Planner'));
    await user.type(description(), 'Plans trips');
}

async function closeOtherTabs(user, name) {
    await user.click(screen.getByRole('button', { name: `Actions for ${name} tab` }));
    await user.click(screen.getByRole('menuitem', { name: 'Close other tabs' }));
}

beforeEach(() => {
    localStorage.clear();
    invalidateModelCache();
    globalThis.fetch = vi.fn(async (url) => ({
        ok: true,
        status: 200,
        json: async () => REPLIES[String(url).split('?')[0]] ?? {},
    }));
});

describe('Settings with unsaved changes', () => {
    it('asks before another settings tab opens and stays on Keep editing', async () => {
        const user = await openApp();
        await editVision(user);
        await user.click(tab('Skills'));
        expect(screen.getByRole('dialog')).toHaveTextContent(
            'You’ve edited the Vision model settings. Leaving now discards those changes.',
        );
        await user.click(screen.getByRole('button', { name: 'Keep editing' }));
        expect(await maxOutput()).toHaveValue(4096);

        await user.click(tab('Skills'));
        await user.click(screen.getByRole('button', { name: 'Discard changes' }));
        expect(tab('Skills')).toHaveAttribute('aria-selected', 'true');
        await user.click(tab('System'));
        await user.click(await screen.findByTestId('vision-advanced-toggle'));
        expect(await maxOutput()).toHaveValue(null);
    });

    it('asks when the gear button on another page would open the Skills tab', async () => {
        const user = await openApp();
        await editVision(user);
        await openAgents(user);
        await user.click(screen.getByTestId('sidebar-settings'));
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'Keep editing' }));
        expect(await maxOutput()).toHaveValue(4096);
    });

    it('keeps the changes without asking while another page is in front', async () => {
        const user = await openApp();
        await editVision(user);
        await openAgents(user);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        await user.click(tab('Settings'));
        expect(await maxOutput()).toHaveValue(4096);
    });

    it('asks before the page closes', async () => {
        const user = await openApp();
        await editVision(user);
        await closeTab(user, 'Settings');
        await user.click(screen.getByRole('button', { name: 'Keep editing' }));
        expect(await maxOutput()).toHaveValue(4096);

        await closeTab(user, 'Settings');
        await user.click(screen.getByRole('button', { name: 'Discard changes' }));
        expect(screen.queryByTestId('settings-page')).not.toBeInTheDocument();
    });

    it('closes without asking once the changes are discarded', async () => {
        const user = await openApp();
        await editVision(user);
        await user.click(screen.getByRole('button', { name: 'Discard' }));
        await closeTab(user, 'Settings');
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(screen.queryByTestId('settings-page')).not.toBeInTheDocument();
    });
});

describe('Agents with unsaved changes', () => {
    it('asks before the page closes', async () => {
        const user = await openApp();
        await editPlanner(user);
        await closeTab(user, 'Agents');
        expect(screen.getByRole('dialog')).toHaveTextContent(
            'You’ve edited this agent. Leaving now discards those changes.',
        );
        await user.click(screen.getByRole('button', { name: 'Keep editing' }));
        expect(description()).toHaveValue('Plans trips');

        await closeTab(user, 'Agents');
        await user.click(screen.getByRole('button', { name: 'Discard changes' }));
        expect(screen.queryByTestId('agents-view')).not.toBeInTheDocument();
    });

    it('closes without asking once the changes are discarded', async () => {
        const user = await openApp();
        await editPlanner(user);
        await user.click(screen.getByRole('button', { name: 'Discard' }));
        await closeTab(user, 'Agents');
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(screen.queryByTestId('agents-view')).not.toBeInTheDocument();
    });
});

it('names every page with unsaved changes before Close other tabs', async () => {
    const user = await openApp();
    await editVision(user);
    await editPlanner(user);
    await user.click(tab('Chat'));
    await closeOtherTabs(user, 'Chat');
    expect(screen.getByRole('dialog')).toHaveTextContent(
        'You’ve edited the Vision model settings and this agent. Leaving now discards those changes.',
    );
    await user.click(screen.getByRole('button', { name: 'Keep editing' }));
    expect(screen.getByTestId('settings-page')).toBeInTheDocument();
    expect(screen.getByTestId('agents-view')).toBeInTheDocument();

    await closeOtherTabs(user, 'Chat');
    await user.click(screen.getByRole('button', { name: 'Discard changes' }));
    expect(screen.queryByTestId('settings-page')).not.toBeInTheDocument();
    expect(screen.queryByTestId('agents-view')).not.toBeInTheDocument();
    expect(tab('Chat')).toHaveAttribute('aria-selected', 'true');
});
