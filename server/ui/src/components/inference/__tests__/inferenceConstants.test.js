import { describe, expect, it } from 'vitest';

import {
    isAvailable,
    isSupported,
    resolveInferenceCapabilities,
    sanitizeProfileForModel,
} from '../inferenceConstants.js';

describe('resolveInferenceCapabilities', () => {
    it('uses discovered Responses controls for an Aperture GPT model', () => {
        const capabilities = resolveInferenceCapabilities('aperture', {
            name: 'gpt-5.6-luna',
            wire_api: 'Responses',
            request_format: 'openai_responses',
            inference_controls: [
                'num_predict', 'max_iterations', 'compaction_threshold', 'think',
                'reasoning_effort', 'reasoning_summary',
            ],
            supports_thinking: true,
            thinking_control: 'reasoning_effort',
            thinking_levels: ['none', 'low', 'medium', 'high', 'xhigh', 'max'],
            context_window: 1_050_000,
            max_output_tokens: 128_000,
        });

        expect(capabilities.api).toBe('openai_responses');
        expect(capabilities.detected).toBe(true);
        expect(isSupported('context_window', capabilities)).toBe(false);
        expect(capabilities.thinkingControl).toBe('reasoning_effort');
        expect(capabilities.thinkingLevels).toEqual([
            'none', 'low', 'medium', 'high', 'xhigh', 'max',
        ]);
        expect(isSupported('reasoning_effort', capabilities)).toBe(true);
        expect(isSupported('temperature', capabilities)).toBe(false);
        expect(isSupported('top_p', capabilities)).toBe(false);
        expect(isSupported('thinking_budget', capabilities)).toBe(false);
    });

    it('uses Anthropic controls for a Claude model under the same provider', () => {
        const capabilities = resolveInferenceCapabilities('aperture', {
            name: 'claude-sonnet-4-6',
            wire_api: 'Anthropic Messages',
            request_format: 'anthropic_messages',
            inference_controls: [
                'context_window', 'num_predict', 'max_iterations', 'compaction_threshold',
                'think', 'reasoning_effort',
            ],
            supports_thinking: true,
            thinking_control: 'reasoning_effort',
            thinking_levels: ['low', 'medium', 'high', 'max'],
            thinking_default: 'high',
        });

        expect(isSupported('temperature', capabilities)).toBe(false);
        expect(isSupported('top_k', capabilities)).toBe(false);
        expect(isSupported('top_p', capabilities)).toBe(false);
        expect(isSupported('thinking_budget', capabilities)).toBe(false);
        expect(isSupported('reasoning_effort', capabilities)).toBe(true);
        expect(isSupported('reasoning_summary', capabilities)).toBe(false);
        expect(capabilities.thinkingControl).toBe('reasoning_effort');
        expect(capabilities.thinkingLevels).toEqual(['low', 'medium', 'high', 'max']);
        expect(capabilities.thinkingDefault).toBe('high');
    });

    it('honors an explicit non-thinking model descriptor', () => {
        const capabilities = resolveInferenceCapabilities('aperture', {
            name: 'openai/gpt-4.1',
            request_format: 'openai_responses',
            inference_controls: ['temperature', 'top_p', 'num_predict', 'max_iterations'],
            supports_thinking: false,
        });

        expect(isSupported('think', capabilities)).toBe(false);
        expect(isSupported('reasoning_effort', capabilities)).toBe(false);
    });

    it('offers no model settings until the model details arrive', () => {
        const capabilities = resolveInferenceCapabilities('anthropic');

        expect(capabilities.detected).toBe(false);
        expect(capabilities.controls).toEqual([]);
        expect(isSupported('temperature', capabilities)).toBe(false);
        expect(isSupported('think', capabilities)).toBe(false);
    });

    it('uses model-provided Ollama thinking levels and required-thinking metadata', () => {
        const capabilities = resolveInferenceCapabilities('ollama', {
            name: 'gpt-oss:20b',
            request_format: 'ollama',
            inference_controls: ['think', 'reasoning_effort'],
            thinking_control: 'reasoning_effort',
            thinking_levels: ['low', 'medium', 'high'],
            thinking_required: true,
        });

        expect(capabilities.thinkingLevels).toEqual(['low', 'medium', 'high']);
        expect(capabilities.thinkingRequired).toBe(true);
    });
});

describe('sanitizeProfileForModel', () => {
    const claude = resolveInferenceCapabilities('anthropic', {
        name: 'claude-3-5-haiku',
        request_format: 'anthropic_messages',
        inference_controls: ['temperature', 'top_p', 'top_k', 'num_predict', 'think', 'thinking_budget'],
        thinking_control: 'thinking_budget',
        max_output_tokens: 8192,
    });

    it('resets every model setting to auto when the model changes', () => {
        expect(sanitizeProfileForModel({
            name: 'Writer',
            compaction_threshold: 0.6,
            temperature: 1.5,
            top_k: 40,
            top_p: 0.9,
            repeat_penalty: 1.1,
            think: true,
            reasoning_effort: 'high',
            reasoning_summary: 'detailed',
            thinking_budget: 'extended',
            context_window: 32_000,
            num_predict: 60_000,
        }, claude)).toEqual({
            name: 'Writer',
            compaction_threshold: 0.6,
            temperature: null,
            top_k: null,
            top_p: null,
            repeat_penalty: null,
            think: null,
            reasoning_effort: null,
            reasoning_summary: null,
            thinking_budget: null,
            context_window: null,
            num_predict: null,
        });
    });

    it('turns thinking on for a model that always thinks', () => {
        const capabilities = resolveInferenceCapabilities('ollama', {
            name: 'gpt-oss:20b',
            request_format: 'ollama',
            inference_controls: ['think', 'reasoning_effort'],
            thinking_control: 'reasoning_effort',
            thinking_levels: ['low', 'medium', 'high'],
            thinking_required: true,
        });

        expect(sanitizeProfileForModel({ think: false, reasoning_effort: 'high' }, capabilities))
            .toMatchObject({ think: true, reasoning_effort: null });
    });
});

describe('values the model refuses', () => {
    const olderClaude = resolveInferenceCapabilities('anthropic', {
        name: 'claude-sonnet-4-5',
        request_format: 'anthropic_messages',
        inference_controls: ['temperature', 'top_p', 'top_k', 'think', 'thinking_budget'],
        supports_thinking: true,
        thinking_control: 'thinking_budget',
        thinking_excluded_controls: ['temperature', 'top_k'],
        exclusive_controls: [['temperature', 'top_p']],
    });

    it('hides fields that thinking turns off only while thinking', () => {
        expect(isAvailable('temperature', olderClaude, false)).toBe(true);
        expect(isAvailable('temperature', olderClaude, true)).toBe(false);
        expect(isAvailable('top_p', olderClaude, true)).toBe(true);
    });

    it('takes refusal rules only from the model details', () => {
        const capabilities = resolveInferenceCapabilities('openai', {
            request_format: 'openai_responses',
            inference_controls: ['temperature', 'top_p', 'think', 'reasoning_effort'],
        });

        expect(capabilities.thinkingExcludedControls).toEqual([]);
        expect(capabilities.exclusiveControls).toEqual([]);
    });
});
