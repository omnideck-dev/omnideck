import ChevronRightIcon from './icons/ChevronRightIcon';
import Select from './primitives/Select.jsx';
import {
    conflictingFields,
    isAvailable,
    isSupported,
} from './inference';
import styles from './SystemSettings.module.css';

const EFFORT_LABELS = {
    none: 'None',
    minimal: 'Minimal',
    low: 'Low',
    medium: 'Medium',
    high: 'High',
    xhigh: 'Extra high',
    max: 'Maximum',
};

function formatTokens(tokens) {
    if (!tokens) return null;
    if (tokens >= 1_000_000) return `${Math.round(tokens / 100_000) / 10}M`;
    if (tokens >= 1_000) return `${Math.round(tokens / 1_000)}K`;
    return String(tokens);
}

export function ModelDefaultsSummary({ capabilities, role, outputCap = null, options = {} }) {
    if (!capabilities?.detected) return null;
    const details = [
        capabilities.apiLabel,
        capabilities.contextWindow && `${formatTokens(capabilities.contextWindow)} context`,
        capabilities.maxOutputTokens && `${formatTokens(capabilities.maxOutputTokens)} max output`,
    ].filter(Boolean);
    const effectiveCap = outputCap && capabilities.maxOutputTokens
        ? Math.min(outputCap, capabilities.maxOutputTokens)
        : outputCap;
    const explicitOutput = options?.num_predict;
    const outputDetail = explicitOutput != null
        ? `${formatTokens(explicitOutput)} output override`
        : effectiveCap ? `${formatTokens(effectiveCap)}-token role cap` : null;
    const hasSamplingOverrides = ['temperature', 'top_k', 'top_p']
        .some((key) => options?.[key] != null);
    return (
        <div className={styles.modelDetection} data-testid={`${role}-model-detection`}>
            <i className="bi bi-stars" aria-hidden="true" />
            <span>{[
                ...details,
                hasSamplingOverrides ? 'Custom sampling' : 'Auto sampling',
                outputDetail,
            ].filter(Boolean).join(' · ')}</span>
        </div>
    );
}

export default function SpecializedModelOptions({
    role,
    capabilities,
    outputCap = null,
    options,
    think = false,
    open,
    onToggle,
    onPatch,
}) {
    const optionKey = `${role}_options`;
    // Only the vision role can think; the other roles always run without it.
    const thinking = role === 'vision' && (think || capabilities.thinkingRequired);
    // Setting a field clears the values the model refuses alongside it.
    const setOption = (key, value) => {
        const cleared = value == null ? [] : conflictingFields(key, capabilities);
        onPatch({
            [optionKey]: {
                ...(options || {}),
                ...Object.fromEntries(cleared.map((other) => [other, null])),
                [key]: value,
            },
        });
    };
    // Turning thinking on clears the fields thinking turns off.
    const withoutThinkingExcluded = (next) => ({
        ...next,
        ...Object.fromEntries(
            (capabilities.thinkingExcludedControls || [])
                .filter((field) => next[field] != null)
                .map((field) => [field, null]),
        ),
    });
    const hasThinkingLevels = capabilities.thinkingLevels.length > 0;
    const thinkingOptionField = capabilities.thinkingControl;
    const defaultThinkingLevel = capabilities.thinkingDefault;
    const thinkingUsesAutomatic = capabilities.thinkingRequired
        || capabilities.api === 'openai_responses'
        || capabilities.api === 'openai_chat';
    const idleThinkingValue = thinkingUsesAutomatic ? 'automatic' : 'off';
    const thinkingOnValue = thinkingOptionField
        ? options?.[thinkingOptionField] || defaultThinkingLevel
        : 'on';
    const thinkingValue = think ? thinkingOnValue : idleThinkingValue;
    const thinkingOnOptions = hasThinkingLevels
        ? capabilities.thinkingLevels.map((level) => ({
            value: level,
            label: EFFORT_LABELS[level] || level,
        }))
        : [{ value: 'on', label: 'On' }];
    const setThinkingLevel = (value) => {
        const enabled = value !== 'off'
            && (value !== 'automatic' || capabilities.thinkingRequired);
        const next = { ...(options || {}) };
        if (thinkingOptionField) {
            next[thinkingOptionField] = value === 'off' || value === 'automatic' ? null : value;
        }
        onPatch({
            vision_think: enabled,
            [optionKey]: enabled ? withoutThinkingExcluded(next) : next,
        });
    };
    const hasOverrides = Object.values(options || {}).some((value) => value != null) || (role === 'vision' && think);
    const fields = [
        { key: 'temperature', control: 'temperature', label: 'Temperature', step: 0.1, min: 0, max: 2 },
        { key: 'top_k', control: 'top_k', label: 'Top K', step: 1, min: 0 },
        { key: 'top_p', control: 'top_p', label: 'Top P', step: 0.05, min: 0, max: 1 },
        {
            key: 'num_ctx', control: 'context_window',
            label: 'Runtime Context Window',
            step: 1, min: 1,
        },
        {
            key: 'num_predict', control: 'num_predict', label: 'Max Output', step: 1, min: 1,
            max: capabilities.maxOutputTokens || undefined,
        },
    ].filter(({ control }) => isAvailable(control, capabilities, thinking));

    return (
        <>
            <ModelDefaultsSummary capabilities={capabilities} role={role} outputCap={outputCap} options={options} />
            <button
                type="button"
                className={`${styles.groupDisclosure} ${open ? styles.groupDisclosureOpen : ''}`}
                onClick={onToggle}
                aria-expanded={open}
                data-testid={`${role}-advanced-toggle`}
            >
                <ChevronRightIcon className={styles.chev} />
                Advanced inference
            </button>
            {open && (
                <div className={styles.groupBody} data-testid={`${role}-advanced-panel`}>
                    {role === 'vision' && isSupported('think', capabilities) && (
                        <div className={styles.groupRow} data-testid="vision-thinking-level">
                            <div className={styles.settingInfo}>
                                <span className={styles.settingTitle}>
                                    {hasThinkingLevels ? 'Thinking Level' : 'Thinking'}
                                </span>
                                <span className={styles.settingDesc}>
                                    {hasThinkingLevels
                                        ? 'Choose the level supported by this model.'
                                        : 'This model can only turn thinking on or off.'}
                                </span>
                            </div>
                            <Select
                                className={styles.roleSelect}
                                value={thinkingValue}
                                onChange={setThinkingLevel}
                                ariaLabel="Vision thinking level"
                                options={[
                                    thinkingUsesAutomatic
                                        ? { value: 'automatic', label: 'Automatic' }
                                        : { value: 'off', label: 'Off' },
                                    ...thinkingOnOptions,
                                ]}
                            />
                        </div>
                    )}
                    {fields.map(({ key, label, control: _control, ...inputProps }) => (
                        <div key={key} className={styles.groupRow}>
                            <div className={styles.settingInfo}>
                                <span className={styles.settingTitle}>{label}</span>
                                <span className={styles.settingDesc}>
                                    {key === 'num_ctx' && capabilities.contextWindow
                                        ? `Auto uses Ollama’s detected ${formatTokens(capabilities.contextWindow)} context.`
                                        : key === 'num_predict'
                                            ? outputCap
                                                ? `Auto uses the ${outputCap.toLocaleString()}-token role cap.`
                                                : 'Auto uses the role cap.'
                                            : 'Auto uses the selected model’s default.'}
                                </span>
                            </div>
                            <input
                                className={styles.numberInput}
                                type="number"
                                {...inputProps}
                                value={options?.[key] ?? ''}
                                placeholder="Auto"
                                data-testid={`${role}-option-${key}`}
                                onChange={(event) => {
                                    const raw = event.target.value;
                                    setOption(key, raw === '' ? null : Number(raw));
                                }}
                            />
                        </div>
                    ))}
                    {hasOverrides && (
                        <button
                            type="button"
                            className={styles.resetDefaults}
                            onClick={() => onPatch({
                                [optionKey]: {},
                                ...(role === 'vision' ? { vision_think: false } : {}),
                            })}
                        >
                            Restore automatic defaults
                        </button>
                    )}
                </div>
            )}
        </>
    );
}
