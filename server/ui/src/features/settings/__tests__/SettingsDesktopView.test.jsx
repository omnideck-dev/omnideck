import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { invalidateModelCache } from '../../../components/ModelPicker.jsx';
import { ToastProvider } from '../../../components/ToastProvider.jsx';
import { AppDataProvider } from '../../../contexts/AppData.jsx';
import { AppEffectsProvider } from '../../app/AppEffects.jsx';
import { OmnideckHostProvider } from '../../app/OmnideckHost.jsx';
import DesktopLayout from '../../desktop/DesktopLayout.jsx';
import { DesktopViewCloseGuardProvider } from '../../desktop/DesktopViewCloseGuard.jsx';
import useDesktopLayout from '../../desktop/useDesktopLayout.jsx';
import useDesktopViewInteractions from '../../desktop/useDesktopViewInteractions.js';
import { createNavigationView } from '../../navigation/desktopNavigationViews.js';
import SettingsDesktopView from '../SettingsDesktopView.jsx';

const SETTINGS = {
    setup_complete: true,
    default_agent: 'omnideck',
    vision_provider: 'ollama',
    vision_model: 'llava',
    vision_think: false,
    vision_options: {},
};

const REPLIES = {
    '/api/settings': SETTINGS,
    '/api/profiles': [{ id: 'omnideck', name: 'Omnideck' }],
    '/api/providers': { providers: [{ name: 'ollama', label: 'Ollama' }] },
    '/api/skills': [],
    '/api/features': {},
};

function renderView(view) {
    return view.type === 'settings' ? <SettingsDesktopView view={view} /> : <div>Agents page</div>;
}

function Shell() {
    const desktopLayout = useDesktopLayout({ initialView: createNavigationView({ kind: 'agents' }) });
    const { getViewActions, handleCloseView, handleSelectView } = useDesktopViewInteractions({ desktopLayout });
    const openSettings = (tab) => desktopLayout.commands.openView(
        createNavigationView({ kind: 'settings', tab }), 'left',
    );
    return (
        <>
            <button type="button" onClick={() => openSettings('system')}>Open System</button>
            <button type="button" onClick={() => openSettings(null)}>Gear</button>
            <DesktopLayout
                model={desktopLayout.model}
                commands={desktopLayout.commands}
                onSelectView={handleSelectView}
                onCloseView={handleCloseView}
                getViewActions={getViewActions}
                renderView={renderView}
            />
        </>
    );
}

async function typeMaxOutput() {
    const user = userEvent.setup();
    render(
        <OmnideckHostProvider host={null}>
            <ToastProvider>
                <AppDataProvider>
                    <AppEffectsProvider>
                        <DesktopViewCloseGuardProvider><Shell /></DesktopViewCloseGuardProvider>
                    </AppEffectsProvider>
                </AppDataProvider>
            </ToastProvider>
        </OmnideckHostProvider>,
    );
    await user.click(screen.getByRole('button', { name: 'Open System' }));
    await user.click(await screen.findByTestId('vision-advanced-toggle'));
    await user.type(await maxOutput(), '4096');
    return user;
}

const maxOutput = () => screen.findByRole('spinbutton', { name: 'Vision max output' });
const settingsTab = () => within(screen.getByTestId('desktop-tab-group-left')).getByRole('tab', { name: /Settings/ });
const closeSettings = (user) => user.click(screen.getByRole('button', { name: /Close Settings/ }));

describe('Leaving settings with unsaved changes', () => {
    beforeEach(() => {
        invalidateModelCache();
        globalThis.fetch = vi.fn(async (url) => ({
            ok: true,
            json: async () => (url.startsWith('/api/models')
                ? { models: [{
                    name: 'llava', supports_images: true, request_format: 'ollama', inference_controls: ['num_predict'],
                }] }
                : REPLIES[url] ?? {}),
        }));
    });

    it('asks before another settings tab opens and stays on Keep editing', async () => {
        const user = await typeMaxOutput();
        await user.click(screen.getByRole('tab', { name: 'Skills' }));
        expect(screen.getByRole('dialog')).toHaveTextContent(
            'You’ve edited the Vision model settings. Leaving now discards those changes.',
        );
        await user.click(screen.getByRole('button', { name: 'Keep editing' }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(await maxOutput()).toHaveValue(4096);

        await user.click(screen.getByRole('tab', { name: 'Skills' }));
        await user.click(screen.getByRole('button', { name: 'Discard changes' }));
        expect(screen.getByRole('tab', { name: 'Skills' })).toHaveAttribute('aria-selected', 'true');
        await user.click(screen.getByRole('tab', { name: 'System' }));
        await user.click(await screen.findByTestId('vision-advanced-toggle'));
        expect(await maxOutput()).toHaveValue(null);
    });

    it('asks when the gear button would leave the System tab', async () => {
        const user = await typeMaxOutput();
        await user.click(screen.getByRole('button', { name: 'Gear' }));
        expect(screen.getByRole('dialog')).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'Keep editing' }));
        expect(await maxOutput()).toHaveValue(4096);
    });

    it('keeps the changes without asking while another page is in front', async () => {
        const user = await typeMaxOutput();
        await user.click(screen.getByRole('tab', { name: /Agents/ }));
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        await user.click(settingsTab());
        expect(await maxOutput()).toHaveValue(4096);
    });

    it('asks before the Settings page closes', async () => {
        const user = await typeMaxOutput();
        await closeSettings(user);
        await user.click(screen.getByRole('button', { name: 'Keep editing' }));
        expect(await maxOutput()).toHaveValue(4096);

        await closeSettings(user);
        await user.click(screen.getByRole('button', { name: 'Discard changes' }));
        expect(screen.queryByTestId('settings-page')).not.toBeInTheDocument();
    });

    it('asks before Close other tabs closes the Settings page', async () => {
        const user = await typeMaxOutput();
        await user.click(screen.getByRole('tab', { name: /Agents/ }));
        await user.click(screen.getByRole('button', { name: 'Actions for Agents tab' }));
        await user.click(screen.getByRole('menuitem', { name: 'Close other tabs' }));
        expect(screen.getByTestId('settings-page')).toBeInTheDocument();
        await user.click(screen.getByRole('button', { name: 'Discard changes' }));
        expect(screen.queryByTestId('settings-page')).not.toBeInTheDocument();
    });

    it('closes the Settings page without asking once the changes are discarded', async () => {
        const user = await typeMaxOutput();
        await user.click(screen.getByRole('button', { name: 'Discard' }));
        await closeSettings(user);
        expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
        expect(screen.queryByTestId('settings-page')).not.toBeInTheDocument();
    });
});
