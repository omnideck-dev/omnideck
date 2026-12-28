import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, test, vi } from 'vitest';

import ModelPicker, { invalidateModelCache } from '../ModelPicker.jsx';

beforeEach(() => {
    invalidateModelCache();
});

afterEach(() => {
    vi.restoreAllMocks();
});

function mockProviderModels() {
    globalThis.fetch = vi.fn(async (url) => ({
        ok: true,
        json: async () => ({ models: [{ name: `${new URL(url, 'http://localhost').searchParams.get('provider')}-model` }] }),
    }));
}

test('a saved removed provider falls back for browsing without changing the selection', async () => {
    mockProviderModels();
    const onSelect = vi.fn();
    render(<ModelPicker providers={[{ name: 'openrouter' }]} selectedProvider="ollama"
        selectedModel="old-model" onSelect={onSelect} />);
    fireEvent.click(screen.getByTestId('model-picker-trigger'));
    expect(await screen.findByText('openrouter-model')).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith('/api/models?provider=openrouter');
    expect(onSelect).not.toHaveBeenCalled();
    expect(screen.getByTestId('model-picker-trigger')).toHaveAttribute('data-selected-provider', 'ollama');
    fireEvent.keyDown(document, { key: 'Escape' });
    fireEvent.click(screen.getByTestId('model-picker-trigger'));
    fireEvent.click(await screen.findByText('openrouter-model'));
    expect(onSelect).toHaveBeenCalledWith('openrouter', 'openrouter-model', { name: 'openrouter-model' });
});

test('removing the browsed provider while open switches to the remaining provider', async () => {
    mockProviderModels();
    const onSelect = vi.fn();
    const { rerender } = render(<ModelPicker providers={[{ name: 'ollama' }, { name: 'openrouter' }]}
        selectedProvider="ollama" onSelect={onSelect} defaultOpen />);
    expect(await screen.findByText('ollama-model')).toBeInTheDocument();
    fireEvent.change(screen.getByPlaceholderText('Search ollama models…'), { target: { value: 'ollama' } });
    rerender(<ModelPicker providers={[{ name: 'openrouter' }]} selectedProvider="ollama" onSelect={onSelect} defaultOpen />);
    expect(await screen.findByText('openrouter-model')).toBeInTheDocument();
    expect(screen.queryByText('ollama-model')).not.toBeInTheDocument();
    expect(screen.getByPlaceholderText('Search openrouter models…')).toHaveValue('');
    expect(onSelect).not.toHaveBeenCalled();
});

test('an empty catalog disables the picker and recovers when a provider is added', async () => {
    mockProviderModels();
    const { rerender } = render(<ModelPicker providers={[]} selectedProvider="ollama" defaultOpen />);
    expect(screen.getByTestId('model-picker-trigger')).toBeDisabled();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
    rerender(<ModelPicker providers={[{ name: 'openrouter' }]} selectedProvider="ollama" defaultOpen />);
    expect(await screen.findByText('openrouter-model')).toBeInTheDocument();
    rerender(<ModelPicker providers={[]} selectedProvider="ollama" defaultOpen />);
    expect(screen.getByTestId('model-picker-trigger')).toBeDisabled();
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

test('late model results from a removed provider do not replace the current list', async () => {
    let finishOld;
    globalThis.fetch = vi.fn((url) => url.endsWith('ollama')
        ? new Promise((resolve) => { finishOld = resolve; })
        : Promise.resolve({ ok: true, json: async () => ({ models: [{ name: 'current-model' }] }) }));
    const { rerender } = render(<ModelPicker providers={[{ name: 'ollama' }, { name: 'openrouter' }]}
        selectedProvider="ollama" defaultOpen />);
    rerender(<ModelPicker providers={[{ name: 'openrouter' }]} selectedProvider="ollama" defaultOpen />);
    expect(await screen.findByText('current-model')).toBeInTheDocument();
    await act(async () => { finishOld({ ok: true, json: async () => ({ models: [{ name: 'stale-model' }] }) }); });
    expect(screen.queryByText('stale-model')).not.toBeInTheDocument();
    expect(screen.getByText('current-model')).toBeInTheDocument();
});

test('keeps a configured saved provider even when it is not first', async () => {
    mockProviderModels();
    render(<ModelPicker providers={[{ name: 'ollama' }, { name: 'openrouter' }]}
        selectedProvider="openrouter" defaultOpen />);
    expect(await screen.findByText('openrouter-model')).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch).toHaveBeenCalledWith('/api/models?provider=openrouter');
});

test('manually refreshes models pulled outside the application', async () => {
    let models = [{ name: 'llama3.2:latest' }];
    globalThis.fetch = vi.fn(() => Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ models }),
    }));

    render(
        <ModelPicker
            providers={[{ name: 'ollama', label: 'Ollama' }]}
            selectedProvider="ollama"
            selectedModel=""
            onSelect={vi.fn()}
            defaultOpen
        />,
    );

    expect(await screen.findByText('llama3.2:latest')).toBeInTheDocument();

    models = [
        { name: 'llama3.2:latest' },
        { name: 'deepseek-r1:cloud' },
    ];
    fireEvent.click(screen.getByTestId('model-picker-refresh'));

    expect(await screen.findByText('deepseek-r1:cloud')).toBeInTheDocument();
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalledTimes(2));
});

test('refreshes every open picker displaying the same provider', async () => {
    let models = [{ name: 'qwen3:latest' }];
    globalThis.fetch = vi.fn(() => Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({ models }),
    }));

    render(
        <>
            <ModelPicker providers={[{ name: 'ollama' }]} defaultOpen />
            <ModelPicker providers={[{ name: 'ollama' }]} defaultOpen />
        </>,
    );

    await waitFor(() => expect(screen.getAllByText('qwen3:latest')).toHaveLength(2));

    models = [{ name: 'qwen3:latest' }, { name: 'qwen3-coder:cloud' }];
    fireEvent.click(screen.getAllByTestId('model-picker-refresh')[0]);

    await waitFor(() => expect(screen.getAllByText('qwen3-coder:cloud')).toHaveLength(2));
    expect(globalThis.fetch).toHaveBeenCalledTimes(2);
});

test('shows the gateway display name while selecting the model id', async () => {
    const onSelect = vi.fn();
    globalThis.fetch = vi.fn(() => Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
            models: [{
                name: 'claude-sonnet-4-6',
                display_name: 'Claude Sonnet 4.6',
                wire_api: 'Anthropic Messages',
            }],
        }),
    }));

    render(
        <ModelPicker
            providers={[{ name: 'aperture', label: 'Tailscale Aperture' }]}
            selectedProvider="aperture"
            selectedModel=""
            onSelect={onSelect}
            defaultOpen
        />,
    );

    fireEvent.click(await screen.findByText('Claude Sonnet 4.6'));

    expect(onSelect).toHaveBeenCalledWith(
        'aperture',
        'claude-sonnet-4-6',
        expect.objectContaining({ wire_api: 'Anthropic Messages' }),
    );
});

test('resolves the selected model metadata while the picker is closed', async () => {
    const onModelResolved = vi.fn();
    globalThis.fetch = vi.fn(() => Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
            models: [{
                name: 'gpt-5.6-luna',
                request_format: 'openai_responses',
                inference_controls: ['think', 'reasoning_effort'],
            }],
        }),
    }));

    render(
        <ModelPicker
            providers={[{ name: 'aperture' }]}
            selectedProvider="aperture"
            selectedModel="gpt-5.6-luna"
            onSelect={vi.fn()}
            onModelResolved={onModelResolved}
        />,
    );

    await waitFor(() => expect(onModelResolved).toHaveBeenCalledWith(
        'aperture',
        'gpt-5.6-luna',
        expect.objectContaining({ request_format: 'openai_responses' }),
    ));
    expect(globalThis.fetch).toHaveBeenCalledTimes(1);
});

test('shows the input and output price per million tokens when the provider lists one', async () => {
    globalThis.fetch = vi.fn(() => Promise.resolve({
        ok: true,
        status: 200,
        json: async () => ({
            models: [
                { name: 'anthropic/claude-haiku-4.5', input_price: 1, output_price: 5 },
                { name: 'openai/gpt-5-nano', input_price: 0.05, output_price: 0.4 },
                { name: 'meta/muse-ember-1.1:free', input_price: 0, output_price: 0 },
                { name: 'openrouter/auto' },
            ],
        }),
    }));

    render(
        <ModelPicker
            providers={[{ name: 'openrouter', label: 'OpenRouter' }]}
            selectedProvider="openrouter"
            selectedModel=""
            onSelect={vi.fn()}
            defaultOpen
        />,
    );

    const row = async (name) => (await screen.findByText(name)).closest('[data-testid="model-item"]');
    expect(await row('anthropic/claude-haiku-4.5')).toHaveTextContent('$1 / $5');
    expect(await row('openai/gpt-5-nano')).toHaveTextContent('$0.05 / $0.40');
    expect(await row('meta/muse-ember-1.1:free')).toHaveTextContent('free');
    expect((await row('openrouter/auto')).textContent).not.toMatch(/\$|free/);
});

async function openPicker(models) {
    globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ models }) }));
    render(<ModelPicker providers={[{ name: 'aperture' }]} selectedProvider="aperture" defaultOpen />);
    await waitFor(() => expect(screen.queryByText('Loading…')).not.toBeInTheDocument());
}

function search(text) {
    fireEvent.change(screen.getByPlaceholderText('Search aperture models…'), { target: { value: text } });
    return screen.queryAllByTestId('model-item').map((row) => row.getAttribute('data-model-name'));
}

test('search finds a model by its display name or its id', async () => {
    await openPicker([
        { name: 'vendor-a1', display_name: 'Claude Haiku 5.5' },
        { name: 'vendor-b2', display_name: 'GPT 6.1 Sol' },
    ]);
    expect(search('haiku 5.5')).toEqual(['vendor-a1']);
    expect(search('VENDOR-B2')).toEqual(['vendor-b2']);
    expect(search('sol vendor')).toEqual(['vendor-b2']);
});

test('search matches words in any order and keeps the provider order', async () => {
    await openPicker([
        { name: 'gpt-6.1-terra' },
        { name: 'gpt-6.1-sol' },
        { name: 'gpt-6-sol' },
        { name: 'gpt-5.6-sol' },
    ]);
    expect(search('sol gpt')).toEqual(['gpt-6.1-sol', 'gpt-6-sol', 'gpt-5.6-sol']);
    expect(search('6.1 gpt')).toEqual(['gpt-6.1-terra', 'gpt-6.1-sol']);
});

test('search ignores punctuation, capital letters and gaps before a number', async () => {
    await openPicker([
        { name: 'anthropic/claude-opus-5.6' },
        { name: 'claude-opus-5-6' },
        { name: 'qwen3.8:27b-q8_0' },
        { name: 'qwen/qwen-2.5-72b-instruct' },
    ]);
    const opus = ['anthropic/claude-opus-5.6', 'claude-opus-5-6'];
    expect(search('Claude Opus 5.6')).toEqual(opus);
    expect(search('claude_opus:5-6')).toEqual(opus);
    expect(search('opus5.6')).toEqual(opus);
    expect(search('  opus   5.6  ')).toEqual(opus);
    expect(search('qwen 3.8')).toEqual(['qwen3.8:27b-q8_0']);
    expect(search('qwen2.5')).toEqual(['qwen/qwen-2.5-72b-instruct']);
});

test('search finds a model by its exact id', async () => {
    const names = [
        'anthropic/claude-opus-5.6:batch',
        'claude-haiku-4-5-20251001',
        'hf.co/unsloth/Qwen3.5-35B-A3B-GGUF:UD-Q8_K_XL',
        '~google/gemini-flash-latest',
        'gpt-4o-mini',
    ];
    await openPicker(names.map((name) => ({ name })));
    names.forEach((name) => expect(search(name)).toEqual([name]));
});

test('search does not join or split numbers that belong to different parts of a name', async () => {
    await openPicker([
        { name: 'claude-haiku-5-5' },
        { name: 'claude-haiku-4-5-20251001', display_name: 'Claude Haiku 4.5' },
        { name: 'z-ai/glm-4.7' },
        { name: 'minimax/minimax-m4' },
        { name: 'x-ai/grok-4.3:batch' },
        { name: 'mistralai/ministral-3b' },
        { name: 'qwen3.8-27b' },
    ]);
    expect(search('haiku 5.5')).toEqual(['claude-haiku-5-5']);
    expect(search('haiku 5 5')).toEqual(['claude-haiku-5-5']);
    expect(search('haiku 5.2')).toEqual([]);
    expect(search('haiku 2025')).toEqual(['claude-haiku-4-5-20251001']);
    expect(search('m4')).toEqual(['minimax/minimax-m4']);
    expect(search('3b')).toEqual(['mistralai/ministral-3b']);
    expect(search('qwen 2')).toEqual([]);
});

test('a search of only spaces or punctuation shows the full list', async () => {
    await openPicker([{ name: 'gpt-6-sol' }, { name: 'gpt-6-luna' }]);
    expect(search('   ')).toEqual(['gpt-6-sol', 'gpt-6-luna']);
    expect(search(' -./:_ ')).toEqual(['gpt-6-sol', 'gpt-6-luna']);
});

test('a search with no match says so', async () => {
    await openPicker([{ name: 'gpt-6-sol' }]);
    expect(search(' gemini 9 ')).toEqual([]);
    expect(screen.getByText('No matches for "gemini 9"')).toBeInTheDocument();
});

test('searching an empty list says there are no models', async () => {
    await openPicker([]);
    ['  ', '-', 'gpt'].forEach((text) => {
        expect(search(text)).toEqual([]);
        expect(screen.getByText('No models available')).toBeInTheDocument();
    });
});
