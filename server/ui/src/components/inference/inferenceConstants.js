const INFERENCE_FIELDS = [
    'temperature', 'top_k', 'top_p', 'repeat_penalty',
    'think', 'reasoning_effort', 'thinking_budget',
];

export const MODEL_OPTION_FIELDS = [...INFERENCE_FIELDS, 'num_predict'];

const API_LABELS = {
    ollama: 'Ollama',
    openai_responses: 'Responses API',
    openai_chat: 'Chat Completions',
    anthropic_messages: 'Anthropic Messages',
};

const EFFORT_LABELS = {
    none: 'None',
    minimal: 'Minimal',
    standard: 'Standard',
    extended: 'Extended',
    low: 'Low',
    medium: 'Medium',
    high: 'High',
    xhigh: 'Extra high',
    max: 'Maximum',
    on: 'On',
};

const UNSET_THINKING_OPTIONS = {
    off: { value: 'off', label: 'Off' },
    automatic: { value: 'automatic', label: 'Automatic' },
};

const LOWEST_THINKING_OPTION = { value: 'lowest', label: 'Lowest (default)' };

/**
 * Resolve the controls for one provider/model pair from the model details the
 * server sends. Without details no model setting is offered, so nothing can
 * be set that the model might refuse.
 */
export function resolveInferenceCapabilities(provider, modelInfo = null) {
    const api = modelInfo?.request_format || null;
    const controls = [...new Set(modelInfo?.inference_controls || [])];
    const thinkingLevels = modelInfo?.thinking_levels || [];
    const thinkingDefault = thinkingLevels.includes(modelInfo?.thinking_default)
        ? modelInfo.thinking_default
        : null;
    return {
        provider,
        api,
        apiLabel: modelInfo?.wire_api || API_LABELS[api] || provider,
        controls,
        thinkingExcludedControls: (modelInfo?.thinking_excluded_controls || [])
            .filter((field) => controls.includes(field)),
        exclusiveControls: (modelInfo?.exclusive_controls || [])
            .map((group) => group.filter((field) => controls.includes(field)))
            .filter((group) => group.length > 1),
        thinkingControl: modelInfo?.thinking_control || null,
        thinkingLevels,
        thinkingDefault,
        thinkingRequired: modelInfo?.thinking_required === true,
        thinkingWhenUnset: modelInfo?.thinking_when_unset || null,
        detected: Boolean(modelInfo),
        contextWindow: modelInfo?.context_window ?? null,
        maxOutputTokens: modelInfo?.max_output_tokens ?? null,
        defaultOutputTokens: modelInfo?.default_output_tokens ?? null,
    };
}

export function isSupported(field, capabilities) {
    return capabilities.controls.includes(field);
}

export function thinkingMenu(capabilities, think, level, { lowestWhenUnset = false } = {}) {
    const hasLevels = capabilities.thinkingLevels.length > 0;
    const thinksWhenUnset = ['default', 'automatic'].includes(capabilities.thinkingWhenUnset);
    const unsetOption = lowestWhenUnset && thinksWhenUnset
        ? LOWEST_THINKING_OPTION
        : UNSET_THINKING_OPTIONS[capabilities.thinkingWhenUnset];
    const unsetValue = capabilities.thinkingWhenUnset === 'default' && !unsetOption
        ? (hasLevels ? capabilities.thinkingDefault : 'on')
        : unsetOption?.value || 'off';
    const levels = (hasLevels ? capabilities.thinkingLevels : ['on']).map((value) => {
        const label = EFFORT_LABELS[value] || value;
        return { value, label: value === unsetValue ? `${label} (default)` : label };
    });
    const thinkingValue = hasLevels ? level || capabilities.thinkingDefault || unsetValue : 'on';
    return {
        value: think ? thinkingValue : unsetValue,
        options: unsetOption ? [unsetOption, ...levels] : levels,
    };
}

export function isUnsetThinkingChoice(value) {
    return [...Object.values(UNSET_THINKING_OPTIONS), LOWEST_THINKING_OPTION].some((option) => option.value === value);
}

/** Whether a field can be set for this model with thinking on or off. */
export function isAvailable(field, capabilities, think) {
    if (!isSupported(field, capabilities)) return false;
    const thinking = Boolean(think) || capabilities.thinkingRequired;
    return !(thinking && (capabilities.thinkingExcludedControls || []).includes(field));
}

/** Fields the model refuses alongside *field*. */
export function conflictingFields(field, capabilities) {
    return (capabilities.exclusiveControls || [])
        .filter((group) => group.includes(field))
        .flat()
        .filter((other) => other !== field);
}

/** Normalize a profile draft after selecting a different provider/model. */
export function sanitizeProfileForModel(profile, capabilities) {
    const next = { ...profile, context_window: null };
    for (const field of MODEL_OPTION_FIELDS) next[field] = null;
    if (capabilities.thinkingRequired) next.think = true;
    return next;
}
