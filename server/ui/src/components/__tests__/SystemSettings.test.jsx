import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import SystemSettings from '../SystemSettings.jsx';
import { invalidateModelCache } from '../ModelPicker.jsx';
import { ToastProvider } from '../ToastProvider.jsx';
import { OmnideckHostProvider } from '../../features/app/OmnideckHost.jsx';

const refreshFeatures = vi.fn();
const providersHook = { providers: [], refresh: vi.fn() };
const providerCatalogHook = { catalog: [], refresh: vi.fn() };

vi.mock('../../contexts/AppData.jsx', () => ({
    useAppData: () => ({ providersHook, providerCatalogHook, refreshFeatures }),
}));

const KEY_CODE = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'b', 'a'];

function typeKeyCode() {
    for (const key of KEY_CODE) fireEvent.keyDown(window, { key });
}

let savedGoalsEnabled = false;

describe('SystemSettings', () => {
    beforeEach(() => {
        localStorage.clear();
        savedGoalsEnabled = false;
        providersHook.providers = [];
        providersHook.refresh.mockReset();
        providerCatalogHook.refresh.mockReset();
        invalidateModelCache();
        refreshFeatures.mockReset();
        globalThis.fetch = vi.fn((url, init = {}) => {
            if (url === '/api/settings' && init.method === 'PUT') {
                return Promise.resolve({
                    ok: true,
                    json: async () => ({
                        setup_complete: true,
                        default_agent: 'omnideck',
                        custom_apps_enabled: true,
                        custom_tools_enabled: true,
                        goals_enabled: true,
                        aperture_enabled: true,
                    }),
                });
            }
            if (url === '/api/settings') {
                return Promise.resolve({
                    ok: true,
                    json: async () => ({
                        setup_complete: true,
                        default_agent: 'omnideck',
                        custom_apps_enabled: false,
                        custom_tools_enabled: false,
                        goals_enabled: savedGoalsEnabled,
                        aperture_enabled: false,
                    }),
                });
            }
            if (url === '/api/profiles') {
                return Promise.resolve({
                    ok: true,
                    json: async () => [{ id: 'omnideck', name: 'Omnideck' }],
                });
            }
            return Promise.resolve({ ok: true, json: async () => ({}) });
        });
    });

    it('persists Apps and refreshes shell feature state', async () => {
        await act(async () => {
            render(
                <OmnideckHostProvider host={null}>
                    <ToastProvider>
                        <SystemSettings />
                    </ToastProvider>
                </OmnideckHostProvider>,
            );
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        const toggle = await screen.findByRole('switch', { name: 'Apps' });
        expect(screen.getByText(/Apps let your omnideck agents build and run personalized tools/)).toBeInTheDocument();
        expect(screen.getByText(/Backward compatibility is not guaranteed/)).toBeInTheDocument();
        expect(toggle).not.toBeChecked();
        await act(async () => {
            fireEvent.click(toggle);
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledWith(
            '/api/settings',
            expect.objectContaining({
                method: 'PUT',
                body: JSON.stringify({ custom_apps_enabled: true }),
            }),
        ));
        await waitFor(() => expect(refreshFeatures).toHaveBeenCalledOnce());
        expect(toggle).toBeChecked();
    });

    it('persists Tailscale Aperture and refreshes the provider catalog and list', async () => {
        await act(async () => {
            render(
                <OmnideckHostProvider host={null}>
                    <ToastProvider>
                        <SystemSettings />
                    </ToastProvider>
                </OmnideckHostProvider>,
            );
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        const toggle = await screen.findByRole('switch', { name: 'Tailscale Aperture' });
        expect(toggle).not.toBeChecked();
        await act(async () => {
            fireEvent.click(toggle);
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledWith(
            '/api/settings',
            expect.objectContaining({
                method: 'PUT',
                body: JSON.stringify({ aperture_enabled: true }),
            }),
        ));
        await waitFor(() => expect(providerCatalogHook.refresh).toHaveBeenCalledOnce());
        expect(providersHook.refresh).toHaveBeenCalledOnce();
        expect(refreshFeatures).not.toHaveBeenCalled();
        expect(toggle).toBeChecked();
    });

    it('persists Custom Tools and refreshes shell feature state', async () => {
        await act(async () => {
            render(
                <OmnideckHostProvider host={null}>
                    <ToastProvider>
                        <SystemSettings />
                    </ToastProvider>
                </OmnideckHostProvider>,
            );
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        const toggle = await screen.findByRole('switch', { name: 'Custom Tools' });
        expect(screen.getByText(/The agent can create, save, and run reusable tools/)).toBeInTheDocument();
        expect(toggle).not.toBeChecked();
        await act(async () => {
            fireEvent.click(toggle);
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledWith(
            '/api/settings',
            expect.objectContaining({
                method: 'PUT',
                body: JSON.stringify({ custom_tools_enabled: true }),
            }),
        ));
        await waitFor(() => expect(refreshFeatures).toHaveBeenCalledOnce());
        expect(toggle).toBeChecked();
    });

    it('persists the opt-in Goals setting and refreshes feature availability', async () => {
        render(<OmnideckHostProvider host={null}><ToastProvider><SystemSettings /></ToastProvider></OmnideckHostProvider>);
        await screen.findByRole('switch', { name: 'Apps' });
        typeKeyCode();
        const toggle = await screen.findByRole('switch', { name: 'Goals' });
        expect(toggle).not.toBeChecked();
        expect(screen.getByTestId('goals-toggle')).toHaveTextContent(
            'Turning this off stops all goals. Turn it back on and they continue where they left off.',
        );
        fireEvent.click(toggle);
        await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledWith('/api/settings', expect.objectContaining({ method: 'PUT', body: JSON.stringify({ goals_enabled: true }) })));
        await waitFor(() => expect(refreshFeatures).toHaveBeenCalledOnce());
        expect(toggle).toBeChecked();
    });

    it('groups related settings while keeping model pickers distinct', async () => {
        const host = {
            currentUpdate: vi.fn().mockResolvedValue(null),
            checkForUpdate: vi.fn().mockResolvedValue(null),
            installUpdate: vi.fn().mockResolvedValue(undefined),
        };

        await act(async () => {
            render(
                <OmnideckHostProvider host={host}>
                    <ToastProvider>
                        <SystemSettings />
                    </ToastProvider>
                </OmnideckHostProvider>,
            );
            await new Promise((resolve) => setTimeout(resolve, 0));
        });

        const updates = await screen.findByTestId('updates-settings-group');
        expect(within(updates).getByText('omnideck is up to date')).toBeInTheDocument();
        expect(within(updates).getByRole('switch', { name: 'Install updates automatically' })).toBeInTheDocument();

        const experimental = screen.getByTestId('experimental-settings-group');
        expect(within(experimental).getByRole('switch', { name: 'Apps' })).toBeInTheDocument();
        expect(within(experimental).getByRole('switch', { name: 'Custom Tools' })).toBeInTheDocument();

        expect(screen.getByText('Utility Models')).toBeInTheDocument();
        expect(screen.queryByText('Model Defaults')).not.toBeInTheDocument();
        const models = screen.getByTestId('model-defaults-group');
        expect(within(models).getByText('Vision')).toBeInTheDocument();
        expect(within(models).getByText('Compaction')).toBeInTheDocument();
        expect(within(models).getByText('Title generation')).toBeInTheDocument();
        expect(within(models).getAllByTestId('model-picker')).toHaveLength(3);
    });

    it('hides an early access row by default and always shows experimental rows', async () => {
        render(<OmnideckHostProvider host={null}><ToastProvider><SystemSettings /></ToastProvider></OmnideckHostProvider>);
        expect(await screen.findByRole('switch', { name: 'Apps' })).toBeVisible();
        expect(screen.getByRole('switch', { name: 'Custom Tools' })).toBeVisible();
        expect(screen.queryByRole('switch', { name: 'Goals' })).not.toBeInTheDocument();
    });

    it('shows an early access row after the key code and remembers it', async () => {
        const view = render(<OmnideckHostProvider host={null}><ToastProvider><SystemSettings /></ToastProvider></OmnideckHostProvider>);
        await screen.findByRole('switch', { name: 'Apps' });
        typeKeyCode();
        expect(await screen.findByRole('switch', { name: 'Goals' })).toBeVisible();
        view.unmount();
        render(<OmnideckHostProvider host={null}><ToastProvider><SystemSettings /></ToastProvider></OmnideckHostProvider>);
        expect(await screen.findByRole('switch', { name: 'Goals' })).toBeVisible();
    });

    it('shows an early access row while its setting is on', async () => {
        savedGoalsEnabled = true;
        render(<OmnideckHostProvider host={null}><ToastProvider><SystemSettings /></ToastProvider></OmnideckHostProvider>);
        expect(await screen.findByRole('switch', { name: 'Goals' })).toBeChecked();
    });

    it('detects independent model defaults for vision, compaction, and titles', async () => {
        providersHook.providers = [{ name: 'aperture', label: 'Tailscale Aperture' }];
        const settings = {
            setup_complete: true,
            default_agent: 'omnideck',
            vision_provider: 'aperture',
            vision_model: 'openai.gpt-5.6-luna',
            vision_think: false,
            vision_options: {},
            compaction_provider: 'aperture',
            compaction_model: 'openai.gpt-5.6-luna',
            compaction_options: {},
            title_provider: 'aperture',
            title_model: 'openai.gpt-5.6-luna',
            utility_output_caps: { vision: 2048, compaction: 8192, title: 50 },
        };
        globalThis.fetch = vi.fn((url) => {
            if (url.startsWith('/api/models')) {
                return Promise.resolve({
                    ok: true,
                    json: async () => ({ models: [{
                        name: 'openai.gpt-5.6-luna',
                        context_window: 1_050_000,
                        max_output_tokens: 128_000,
                        supports_images: true,
                        supports_thinking: true,
                        wire_api: 'Responses',
                        request_format: 'openai_responses',
                        inference_controls: [
                            'temperature', 'top_p', 'num_predict',
                            'think', 'reasoning_effort',
                        ],
                        thinking_control: 'reasoning_effort',
                        thinking_levels: ['none', 'low', 'medium', 'high', 'xhigh', 'max'],
                    }] }),
                });
            }
            if (url === '/api/settings') {
                return Promise.resolve({ ok: true, json: async () => settings });
            }
            if (url === '/api/profiles') {
                return Promise.resolve({
                    ok: true,
                    json: async () => [{ id: 'omnideck', name: 'Omnideck' }],
                });
            }
            return Promise.resolve({ ok: true, json: async () => ({}) });
        });

        render(
            <OmnideckHostProvider host={null}>
                <ToastProvider>
                    <SystemSettings />
                </ToastProvider>
            </OmnideckHostProvider>,
        );

        fireEvent.click(await screen.findByTestId('vision-advanced-toggle'));
        expect(screen.getByTestId('vision-option-num_predict')).toBeInTheDocument();
        expect(screen.queryByTestId('vision-option-temperature')).not.toBeInTheDocument();
        expect(screen.getByTestId('vision-advanced-panel')).toHaveTextContent('Auto uses 2,048 tokens');

        fireEvent.click(screen.getByTestId('compaction-advanced-toggle'));
        expect(screen.queryByTestId('compaction-option-num_ctx')).not.toBeInTheDocument();
        expect(screen.getByTestId('compaction-advanced-panel')).toHaveTextContent('Auto uses 8,192 tokens');
    });

    it('shows and saves the compaction context window for a local Ollama model', async () => {
        providersHook.providers = [{ name: 'ollama', label: 'Ollama' }];
        let settings = {
            setup_complete: true,
            default_agent: 'omnideck',
            compaction_provider: 'ollama',
            compaction_model: 'qwen3:8b',
            compaction_think: false,
            compaction_options: { num_ctx: 32768 },
            utility_output_caps: { vision: 2048, compaction: 8192, title: 50 },
        };
        globalThis.fetch = vi.fn((url, init = {}) => {
            if (url.startsWith('/api/models')) {
                return Promise.resolve({
                    ok: true,
                    json: async () => ({ models: [{
                        name: 'qwen3:8b',
                        context_window: 131_072,
                        supports_thinking: true,
                        request_format: 'ollama',
                        inference_controls: [
                            'temperature', 'top_p', 'num_predict', 'top_k',
                            'repeat_penalty', 'context_window', 'think',
                        ],
                        thinking_when_unset: 'off',
                    }] }),
                });
            }
            if (url === '/api/settings' && init.method === 'PUT') {
                settings = { ...settings, ...JSON.parse(init.body) };
                return Promise.resolve({ ok: true, json: async () => settings });
            }
            if (url === '/api/settings') {
                return Promise.resolve({ ok: true, json: async () => settings });
            }
            if (url === '/api/profiles') {
                return Promise.resolve({ ok: true, json: async () => [{ id: 'omnideck', name: 'Omnideck' }] });
            }
            return Promise.resolve({ ok: true, json: async () => ({}) });
        });

        render(
            <OmnideckHostProvider host={null}>
                <ToastProvider>
                    <SystemSettings />
                </ToastProvider>
            </OmnideckHostProvider>,
        );

        fireEvent.click(await screen.findByTestId('compaction-advanced-toggle'));
        const field = await screen.findByTestId('compaction-option-num_ctx');
        expect(field).toHaveValue(32768);
        expect(screen.getByTestId('compaction-advanced-panel'))
            .toHaveTextContent("Auto uses the model's full 131,072 tokens.");

        const user = userEvent.setup();
        await user.clear(field);
        await user.type(field, '16384');
        await user.click(screen.getByRole('button', { name: 'Save' }));
        await waitFor(() => expect(settings.compaction_options).toEqual({ num_ctx: 16384 }));
        await screen.findByText('Changes saved');

        await user.clear(field);
        await user.click(screen.getByRole('button', { name: 'Save' }));
        await waitFor(() => expect(settings.compaction_options).toEqual({ num_ctx: null }));
    });

    it('saves thinking as off after switching to a vision model that must think', async () => {
        providersHook.providers = [{ name: 'aperture', label: 'Tailscale Aperture' }];
        let settings = {
            setup_complete: true,
            default_agent: 'omnideck',
            vision_provider: 'aperture',
            vision_model: 'plain-vision',
            vision_think: false,
            vision_options: {},
        };
        globalThis.fetch = vi.fn((url, init = {}) => {
            if (url.startsWith('/api/models')) {
                return Promise.resolve({
                    ok: true,
                    json: async () => ({ models: [
                        { name: 'plain-vision', supports_images: true, request_format: 'openai_responses' },
                        {
                            name: 'thinking-vision',
                            supports_images: true,
                            supports_thinking: true,
                            request_format: 'anthropic_messages',
                            inference_controls: ['num_predict', 'think', 'reasoning_effort'],
                            thinking_control: 'reasoning_effort',
                            thinking_levels: ['low', 'medium', 'high'],
                            thinking_default: 'high',
                            thinking_required: true,
                            thinking_when_unset: 'default',
                        },
                    ] }),
                });
            }
            if (url === '/api/settings' && init.method === 'PUT') {
                settings = { ...settings, ...JSON.parse(init.body) };
                return Promise.resolve({ ok: true, json: async () => settings });
            }
            if (url === '/api/settings') {
                return Promise.resolve({ ok: true, json: async () => settings });
            }
            if (url === '/api/profiles') {
                return Promise.resolve({ ok: true, json: async () => [{ id: 'omnideck', name: 'Omnideck' }] });
            }
            return Promise.resolve({ ok: true, json: async () => ({}) });
        });

        render(
            <OmnideckHostProvider host={null}>
                <ToastProvider>
                    <SystemSettings />
                </ToastProvider>
            </OmnideckHostProvider>,
        );

        const picker = await screen.findByTestId('vision-model-picker');
        fireEvent.click(within(picker).getByTestId('model-picker-trigger'));
        fireEvent.click(await screen.findByText('thinking-vision'));

        await waitFor(() => expect(settings.vision_model).toBe('thinking-vision'));
        expect(settings.vision_think).toBe(false);
        fireEvent.click(screen.getByTestId('vision-advanced-toggle'));
        expect(await screen.findByRole('combobox', { name: 'Vision thinking level' }))
            .toHaveTextContent('High (default)');
    });

    it('saves the title thinking level and max output from the real settings screen', async () => {
        providersHook.providers = [{ name: 'aperture', label: 'Tailscale Aperture' }];
        let settings = {
            setup_complete: true,
            default_agent: 'omnideck',
            title_provider: 'aperture',
            title_model: 'gpt-6-sol',
            title_think: false,
            title_options: {},
            utility_output_caps: { vision: 2048, compaction: 8192, title: 50 },
        };
        const saved = [];
        globalThis.fetch = vi.fn((url, init = {}) => {
            if (url.startsWith('/api/models')) {
                return Promise.resolve({
                    ok: true,
                    json: async () => ({ models: [{
                        name: 'gpt-6-sol',
                        max_output_tokens: 128_000,
                        supports_thinking: true,
                        request_format: 'openai_chat',
                        inference_controls: ['num_predict', 'think', 'reasoning_effort'],
                        thinking_control: 'reasoning_effort',
                        thinking_levels: ['none', 'low', 'medium', 'high'],
                        thinking_default: 'medium',
                        thinking_when_unset: 'default',
                    }] }),
                });
            }
            if (url === '/api/settings' && init.method === 'PUT') {
                const patch = JSON.parse(init.body);
                saved.push(patch);
                settings = { ...settings, ...patch };
                return Promise.resolve({ ok: true, json: async () => settings });
            }
            if (url === '/api/settings') {
                return Promise.resolve({ ok: true, json: async () => settings });
            }
            if (url === '/api/profiles') {
                return Promise.resolve({ ok: true, json: async () => [{ id: 'omnideck', name: 'Omnideck' }] });
            }
            return Promise.resolve({ ok: true, json: async () => ({}) });
        });

        render(
            <OmnideckHostProvider host={null}>
                <ToastProvider>
                    <SystemSettings />
                </ToastProvider>
            </OmnideckHostProvider>,
        );

        fireEvent.click(await screen.findByTestId('title-advanced-toggle'));
        const level = await screen.findByRole('combobox', { name: 'Title thinking level' });
        await waitFor(() => expect(level).toHaveTextContent('Lowest (default)'));
        expect(screen.getByText("Auto uses 50 tokens, or the model's own limit when it thinks.")).toBeInTheDocument();

        fireEvent.click(level);
        expect(screen.getAllByRole('option').map((option) => option.getAttribute('title'))).toEqual([
            'Lowest (default)', 'None', 'Low', 'Medium', 'High',
        ]);
        fireEvent.click(screen.getByRole('option', { name: 'Medium' }));
        fireEvent.change(screen.getByTestId('title-option-num_predict'), { target: { value: '400' } });
        expect(saved).toHaveLength(0);
        fireEvent.click(screen.getByRole('button', { name: 'Save' }));
        await screen.findByText('Changes saved');
        expect(saved).toEqual([{ title_think: true, title_options: { reasoning_effort: 'medium', num_predict: 400 } }]);
    });

    function renderUtilityModels({ settings, models }) {
        providersHook.providers = [{ name: 'ollama', label: 'Ollama' }];
        const saved = { current: { setup_complete: true, default_agent: 'omnideck', ...settings } };
        globalThis.fetch = vi.fn((url, init = {}) => {
            if (url.startsWith('/api/models')) return models();
            if (url === '/api/settings' && init.method === 'PUT') {
                saved.current = { ...saved.current, ...JSON.parse(init.body) };
                return Promise.resolve({ ok: true, json: async () => saved.current });
            }
            if (url === '/api/settings') return Promise.resolve({ ok: true, json: async () => saved.current });
            if (url === '/api/profiles') {
                return Promise.resolve({ ok: true, json: async () => [{ id: 'omnideck', name: 'Omnideck' }] });
            }
            return Promise.resolve({ ok: true, json: async () => ({}) });
        });
        render(
            <OmnideckHostProvider host={null}>
                <ToastProvider>
                    <SystemSettings />
                </ToastProvider>
            </OmnideckHostProvider>,
        );
        return saved;
    }

    const modelList = (models) => () => Promise.resolve({ ok: true, json: async () => ({ models }) });

    it('asks for a model when the utility model settings open without one', async () => {
        renderUtilityModels({ settings: {}, models: modelList([]) });

        fireEvent.click(await screen.findByTestId('vision-advanced-toggle'));
        expect(screen.getByTestId('vision-advanced-panel')).toHaveTextContent('Choose a model to see its settings.');
        expect(screen.queryByTestId('inference-details-pending')).not.toBeInTheDocument();
    });

    it('says the model details are not available while the model list loads', async () => {
        let finishLoading;
        const loading = new Promise((resolve) => { finishLoading = resolve; });
        renderUtilityModels({
            settings: { title_provider: 'ollama', title_model: 'qwen3:8b' },
            models: () => loading,
        });

        fireEvent.click(await screen.findByTestId('title-advanced-toggle'));
        expect(within(screen.getByTestId('title-advanced-panel')).getByTestId('inference-details-pending'))
            .toHaveTextContent("Model settings show once this model's details are available.");
        await act(async () => finishLoading({ ok: true, json: async () => ({ models: [] }) }));
    });

    it('says the model details are not available when the model list fails', async () => {
        renderUtilityModels({
            settings: { title_provider: 'ollama', title_model: 'qwen3:8b' },
            models: () => Promise.resolve({ ok: false, status: 502, json: async () => ({ error: 'down' }) }),
        });

        fireEvent.click(await screen.findByTestId('title-advanced-toggle'));
        expect(within(screen.getByTestId('title-advanced-panel')).getByTestId('inference-details-pending'))
            .toBeInTheDocument();
    });

    it('says a utility model has nothing to set when it offers no settings', async () => {
        renderUtilityModels({
            settings: { compaction_provider: 'ollama', compaction_model: 'plain-chat' },
            models: modelList([{
                name: 'plain-chat',
                request_format: 'openai_chat',
                inference_controls: ['temperature', 'top_p'],
            }]),
        });

        fireEvent.click(await screen.findByTestId('compaction-advanced-toggle'));
        expect(await screen.findByText('This model has no settings to change here.')).toBeInTheDocument();
        expect(screen.queryByTestId('inference-details-pending')).not.toBeInTheDocument();
    });

    const LLAVA = {
        name: 'llava',
        supports_images: true,
        supports_thinking: true,
        request_format: 'ollama',
        inference_controls: ['num_predict', 'context_window', 'think'],
        thinking_when_unset: 'off',
        max_output_tokens: 16_384,
    };

    async function openVisionSettings({ options = {}, reply } = {}) {
        providersHook.providers = [{ name: 'ollama', label: 'Ollama' }];
        const server = {
            stored: {
                setup_complete: true,
                default_agent: 'omnideck',
                custom_apps_enabled: false,
                custom_tools_enabled: false,
                vision_provider: 'ollama',
                vision_model: 'llava',
                vision_think: false,
                vision_options: options,
            },
            puts: [],
        };
        const store = (patch) => {
            server.stored = { ...server.stored, ...patch };
            const snapshot = server.stored;
            return { ok: true, json: async () => snapshot };
        };
        globalThis.fetch = vi.fn((url, init = {}) => {
            if (url.startsWith('/api/models')) return modelList([LLAVA, { ...LLAVA, name: 'other-vision' }])();
            if (url === '/api/settings' && init.method === 'PUT') {
                const patch = JSON.parse(init.body);
                server.puts.push(patch);
                return reply ? reply(patch, store) : Promise.resolve(store(patch));
            }
            if (url === '/api/settings') return Promise.resolve({ ok: true, json: async () => server.stored });
            if (url === '/api/profiles') {
                return Promise.resolve({ ok: true, json: async () => [{ id: 'omnideck', name: 'Omnideck' }] });
            }
            return Promise.resolve({ ok: true, json: async () => ({}) });
        });
        const user = userEvent.setup();
        render(<OmnideckHostProvider host={null}><ToastProvider><SystemSettings /></ToastProvider></OmnideckHostProvider>);
        await user.click(await screen.findByTestId('vision-advanced-toggle'));
        const output = await screen.findByRole('spinbutton', { name: 'Vision max output' });
        const context = screen.getByRole('spinbutton', { name: 'Vision context window' });
        return { user, server, output, context };
    }

    function heldReplies() {
        const waiting = [];
        return {
            waiting,
            reply: (patch, store) => new Promise((resolve) => {
                waiting.push(() => resolve(store(patch)));
            }),
        };
    }

    it('saves thinking, context window and max output in one request, only on Save', async () => {
        const { user, server, output, context } = await openVisionSettings();
        expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Discard' })).not.toBeInTheDocument();

        await user.click(screen.getByRole('combobox', { name: 'Vision thinking level' }));
        await user.click(screen.getByRole('option', { name: 'On' }));
        await user.type(context, '32768');
        await user.type(output, '4096');
        expect(screen.getByText('Unsaved changes')).toBeInTheDocument();
        expect(server.puts).toEqual([]);

        await user.click(screen.getByRole('button', { name: 'Save' }));
        expect(await screen.findByText('Changes saved')).toBeInTheDocument();
        expect(server.puts).toEqual([
            { vision_think: true, vision_options: { num_ctx: 32768, num_predict: 4096 } },
        ]);
        expect(output).toHaveValue(4096);
        expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
    });

    it('goes back to the saved values on Discard without a request', async () => {
        const { user, server, output } = await openVisionSettings({ options: { num_predict: 512 } });
        await user.clear(output);
        await user.type(output, '4096');
        await user.click(screen.getByRole('button', { name: 'Discard' }));

        expect(output).toHaveValue(512);
        expect(screen.queryByRole('button', { name: 'Save' })).not.toBeInTheDocument();
        expect(server.puts).toEqual([]);
    });

    it.each([
        ['the server refuses it', () => Promise.resolve({ ok: false, status: 500, json: async () => ({}) }), 'Try again.'],
        ['the connection drops', () => Promise.reject(new TypeError('offline')), 'Check your connection and try again.'],
    ])('keeps the typed values and shows an error when %s', async (_label, failure, advice) => {
        let failing = true;
        const { user, server, output } = await openVisionSettings({
            reply: (patch, store) => (failing ? failure() : Promise.resolve(store(patch))),
        });
        await user.type(output, '4096');
        await user.click(screen.getByRole('button', { name: 'Save' }));

        const error = await screen.findByRole('alert');
        expect(error).toHaveTextContent("Couldn't save changes");
        expect(error).toHaveTextContent(advice);
        expect(output).toHaveValue(4096);
        expect(screen.getByText('Unsaved changes')).toBeInTheDocument();

        failing = false;
        await user.click(screen.getByRole('button', { name: 'Save' }));
        expect(await screen.findByText('Changes saved')).toBeInTheDocument();
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(server.stored.vision_options).toEqual({ num_predict: 4096 });
    });

    it('keeps every digit typed while the reply to a switch is still on the way', async () => {
        const { waiting, reply } = heldReplies();
        const { user, output } = await openVisionSettings({ reply });
        await user.click(screen.getByRole('switch', { name: 'Apps' }));
        await user.type(output, '40');
        await act(async () => waiting.shift()());
        await user.type(output, '96');

        expect(output).toHaveValue(4096);
        expect(screen.getByRole('switch', { name: 'Apps' })).toBeChecked();
    });

    it('sends saves in order and never shows an older value while one is on the way', async () => {
        const { waiting, reply } = heldReplies();
        const { user, server } = await openVisionSettings({ reply });
        const apps = screen.getByRole('switch', { name: 'Apps' });
        await user.click(apps);
        await user.click(apps);
        expect(server.puts).toEqual([{ custom_apps_enabled: true }]);
        expect(apps).not.toBeChecked();

        await act(async () => waiting.shift()());
        expect(apps).not.toBeChecked();
        await waitFor(() => expect(server.puts).toEqual([
            { custom_apps_enabled: true }, { custom_apps_enabled: false },
        ]));
        await act(async () => waiting.shift()());
        expect(apps).not.toBeChecked();
    });

    it('flips a switch back and says so when its save fails', async () => {
        const { user } = await openVisionSettings({
            reply: () => Promise.resolve({ ok: false, status: 500, json: async () => ({}) }),
        });
        const apps = screen.getByRole('switch', { name: 'Apps' });
        await user.click(apps);

        expect(await screen.findByText("Couldn't save changes")).toBeInTheDocument();
        expect(apps).not.toBeChecked();
    });

    it('drops unsaved changes when another model is picked', async () => {
        const { user, server, output } = await openVisionSettings();
        await user.type(output, '4096');
        const picker = screen.getByTestId('vision-model-picker');
        await user.click(within(picker).getByTestId('model-picker-trigger'));
        await user.click(await screen.findByText('other-vision'));

        await waitFor(() => expect(server.stored.vision_model).toBe('other-vision'));
        expect(await screen.findByRole('spinbutton', { name: 'Vision max output' })).toHaveValue(null);
        expect(screen.queryByText('Unsaved changes')).not.toBeInTheDocument();
        expect(server.puts).toEqual([{
            vision_provider: 'ollama', vision_model: 'other-vision', vision_think: false, vision_options: {},
        }]);
    });

    it.each([
        ['999999', 16_384],
        ['4.5', 4],
        ['0', null],
        ['-5', null],
    ])('turns a typed max output of %s into %s on leaving the box', async (typed, settled) => {
        const { user, output } = await openVisionSettings();
        await user.type(output, typed);
        expect(output).toHaveValue(Number(typed));
        await user.tab();
        expect(output).toHaveValue(settled);
    });

    it('keeps unsaved changes while the panel is collapsed and says so on its heading', async () => {
        const { user, output } = await openVisionSettings();
        await user.type(output, '4096');
        const heading = screen.getByTestId('vision-advanced-toggle');
        await user.click(heading);
        expect(heading).toHaveTextContent('Unsaved changes');
        await user.click(heading);
        expect(screen.getByRole('spinbutton', { name: 'Vision max output' })).toHaveValue(4096);
    });
});
