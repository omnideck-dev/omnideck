import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';

import SpecializedModelOptions from '../SpecializedModelOptions.jsx';

const CAPABILITIES = {
    detected: true,
    apiLabel: 'Responses',
    contextWindow: 1_050_000,
    maxOutputTokens: 128_000,
};

describe('SpecializedModelOptions thinking controls', () => {
    it('shows Ollama GPT-OSS thinking levels', async () => {
        const user = userEvent.setup();
        render(
            <SpecializedModelOptions
                role="vision"
                modelChosen
                capabilities={{
                    ...CAPABILITIES,
                    api: 'ollama',
                    controls: ['think'],
                    thinkingControl: 'reasoning_effort',
                    thinkingLevels: ['low', 'medium', 'high'],
                    thinkingDefault: 'medium',
                    thinkingRequired: true,
                    thinkingWhenUnset: 'default',
                }}
                options={{}}
                open
                onToggle={() => {}}
                onSave={() => {}}
                onDirtyChange={() => {}}
            />,
        );

        expect(screen.getByTestId('vision-thinking-level')).toBeInTheDocument();
        await user.click(screen.getByRole('combobox', { name: 'Vision thinking level' }));
        expect(screen.getAllByRole('option').map((option) => option.getAttribute('title'))).toEqual([
            'Low', 'Medium (default)', 'High',
        ]);
    });

    it('turns vision thinking on without a level for an on or off model', async () => {
        const user = userEvent.setup();
        const onSave = vi.fn().mockResolvedValue({ ok: true });
        render(
            <SpecializedModelOptions
                role="vision"
                modelChosen
                capabilities={{
                    ...CAPABILITIES,
                    api: 'ollama',
                    controls: ['think'],
                    thinkingControl: null,
                    thinkingLevels: [],
                    thinkingRequired: false,
                    thinkingWhenUnset: 'off',
                }}
                options={{ num_predict: 256 }}
                open
                onToggle={() => {}}
                onSave={onSave}
                onDirtyChange={() => {}}
            />,
        );

        expect(screen.getByTestId('vision-thinking-level')).toHaveTextContent('Thinking');
        await user.click(screen.getByRole('combobox', { name: 'Vision thinking level' }));
        expect(screen.getAllByRole('option').map((option) => option.dataset.value)).toEqual(['off', 'on']);
        await user.click(screen.getByRole('option', { name: 'On' }));
        expect(onSave).not.toHaveBeenCalled();
        await user.click(screen.getByRole('button', { name: 'Save' }));

        expect(onSave).toHaveBeenCalledWith({ vision_think: true, vision_options: { num_predict: 256 } });
    });

    it.each([
        ['can be turned off', false, 'off', 'Off', 'Medium (default)'],
        ['always think', true, 'default', 'Medium (default)', 'Off'],
    ])('offers the honest idle choice for Claude models that %s', async (
        _label, thinkingRequired, thinkingWhenUnset, shown, hidden,
    ) => {
        const user = userEvent.setup();
        render(
            <SpecializedModelOptions
                role="vision"
                modelChosen
                capabilities={{
                    ...CAPABILITIES,
                    api: 'anthropic_messages',
                    controls: ['think', 'reasoning_effort'],
                    thinkingControl: 'reasoning_effort',
                    thinkingLevels: ['low', 'medium', 'high', 'xhigh', 'max'],
                    thinkingDefault: 'medium',
                    thinkingRequired,
                    thinkingWhenUnset,
                }}
                options={{}}
                open
                onToggle={() => {}}
                onSave={() => {}}
                onDirtyChange={() => {}}
            />,
        );

        await user.click(screen.getByRole('combobox', { name: 'Vision thinking level' }));
        expect(screen.getByRole('option', { name: shown })).toBeInTheDocument();
        expect(screen.queryByRole('option', { name: hidden })).not.toBeInTheDocument();
        expect(screen.queryByRole('option', { name: 'Automatic' })).not.toBeInTheDocument();
    });

    it('shows compaction no sampling fields and saves its thinking', async () => {
        const user = userEvent.setup();
        const onSave = vi.fn().mockResolvedValue({ ok: true });
        render(
            <SpecializedModelOptions
                role="compaction"
                modelChosen
                capabilities={{
                    ...CAPABILITIES,
                    api: 'anthropic_messages',
                    controls: ['temperature', 'top_k', 'top_p', 'context_window', 'num_predict', 'think', 'thinking_budget'],
                    thinkingControl: 'thinking_budget',
                    thinkingLevels: ['minimal', 'standard', 'extended'],
                    thinkingDefault: 'standard',
                    thinkingRequired: false,
                    thinkingWhenUnset: 'off',
                    thinkingExcludedControls: ['temperature', 'top_k', 'top_p'],
                }}
                options={{}}
                open
                onToggle={() => {}}
                onSave={onSave}
                onDirtyChange={() => {}}
            />,
        );

        expect(screen.getByTestId('compaction-option-num_predict')).toBeInTheDocument();
        expect(screen.getByTestId('compaction-option-num_ctx')).toBeInTheDocument();
        for (const key of ['temperature', 'top_k', 'top_p']) {
            expect(screen.queryByTestId(`compaction-option-${key}`)).not.toBeInTheDocument();
        }
        await user.click(screen.getByRole('combobox', { name: 'Compaction thinking level' }));
        await user.click(screen.getByRole('option', { name: 'Extended' }));
        expect(onSave).not.toHaveBeenCalled();
        await user.click(screen.getByRole('button', { name: 'Save' }));

        expect(onSave).toHaveBeenCalledWith({
            compaction_think: true,
            compaction_options: { thinking_budget: 'extended' },
        });
    });
});
