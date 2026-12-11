import styles from './inference.module.css';
import Select from '../primitives/Select.jsx';
import {
    conflictingFields,
    isAvailable,
    isSupported,
    isUnsetThinkingChoice,
    thinkingMenu,
} from './inferenceConstants.js';

const ADVANCED_HELP = {
    temperature: '0.0 = deterministic, 0.7 = general, 1.0+ = creative',
    top_k: '10 = factual, 40 = general, 100+ = creative',
    top_p: '0.5 = focused, 0.9 = general, 1.0 = everything',
    repeat_penalty: '1.0 = off, 1.1 = general, 1.5+ = strongly discourages repetition',
    context: 'Context window in tokens. Higher = more memory, slower',
    compaction: 'How full the context window gets before old messages are summarized',
    reasoning_effort: 'Higher effort can improve difficult work at the cost of latency and tokens',
    think: 'Thinking can improve difficult work at the cost of latency and tokens',
    thinking_budget: 'How many tokens the model can use for reasoning before answering',
};

export default function InferenceAdvanced({ draft, capabilities, onChange }) {
    // Setting a field clears the values the model refuses alongside it, and
    // turning thinking on clears the fields thinking turns off.
    const change = (field, value) => {
        onChange(field, value);
        if (value == null || value === false) return;
        const cleared = field === 'think'
            ? capabilities.thinkingExcludedControls || []
            : conflictingFields(field, capabilities);
        for (const other of cleared) {
            if (draft[other] != null) onChange(other, null);
        }
    };
    const thinking = draft.think || capabilities.thinkingRequired;
    const maxOutputPlaceholder = capabilities.defaultOutputTokens
        ? `auto (${capabilities.defaultOutputTokens.toLocaleString()})`
        : capabilities.maxOutputTokens
            ? `auto (max ${capabilities.maxOutputTokens.toLocaleString()})`
            : 'auto';
    const contextPlaceholder = capabilities.contextWindow
        ? `auto (${capabilities.contextWindow.toLocaleString()})`
        : 'not set';
    const contextHelp = capabilities.contextWindow
        ? 'Higher values use more memory. Leave empty to use the model’s full context.'
        : 'This model doesn’t report its context size. Enter your server’s size so we know when to summarize long chats.';
    const maxOutputHelp = capabilities.defaultOutputTokens
        ? 'Max tokens per response. Leave empty to use the number shown.'
        : 'Max tokens per response. Leave empty to use the provider default.';
    const hasThinkingLevels = capabilities.thinkingLevels.length > 0;
    const thinkingOptionField = capabilities.thinkingControl;
    const thinkingLevelMenu = thinkingMenu(capabilities, draft.think, draft[thinkingOptionField]);
    const setThinkingLevel = (value) => {
        if (isUnsetThinkingChoice(value)) {
            change('think', null);
            if (thinkingOptionField) change(thinkingOptionField, null);
            return;
        }
        change('think', true);
        if (thinkingOptionField) change(thinkingOptionField, value);
    };

    return (
        <>
            {!capabilities.detected && (
                <div className={styles.detailsPending} data-testid="inference-details-pending">
                    <i className="bi bi-info-circle" aria-hidden="true" />
                    <span>Model settings show once this model&apos;s details are available.</span>
                </div>
            )}
            <div className={styles.advancedBody}>
                    {isAvailable('temperature', capabilities, thinking) && (
                    <div className={styles.advancedField}>
                        <label className={styles.fieldRow}>
                            <span className={styles.fieldLabel}>Temperature</span>
                            <input className={styles.numInput} type="number" data-testid="field-temperature" value={draft.temperature ?? ''} onChange={(e) => change('temperature', e.target.value === '' ? null : Number(e.target.value))} min={0} max={2} step={0.1} placeholder="auto" />
                        </label>
                        <span className={styles.fieldHint}>{ADVANCED_HELP.temperature}</span>
                    </div>
                    )}
                    {isAvailable('top_k', capabilities, thinking) && (
                        <div className={styles.advancedField}>
                            <label className={styles.fieldRow}>
                                <span className={styles.fieldLabel}>Top K</span>
                                <input className={styles.numInput} type="number" data-testid="field-top_k" value={draft.top_k ?? ''} onChange={(e) => change('top_k', e.target.value === '' ? null : Number(e.target.value))} min={0} step={1} placeholder="auto" />
                            </label>
                            <span className={styles.fieldHint}>{ADVANCED_HELP.top_k}</span>
                        </div>
                    )}
                    {isAvailable('top_p', capabilities, thinking) && (
                    <div className={styles.advancedField}>
                        <label className={styles.fieldRow}>
                            <span className={styles.fieldLabel}>Top P</span>
                            <input className={styles.numInput} type="number" data-testid="field-top_p" value={draft.top_p ?? ''} onChange={(e) => change('top_p', e.target.value === '' ? null : Number(e.target.value))} min={0} max={1} step={0.05} placeholder="auto" />
                        </label>
                        <span className={styles.fieldHint}>{ADVANCED_HELP.top_p}</span>
                    </div>
                    )}
                    {isSupported('repeat_penalty', capabilities) && (
                        <div className={styles.advancedField}>
                            <label className={styles.fieldRow}>
                                <span className={styles.fieldLabel}>Repeat Penalty</span>
                                <input className={styles.numInput} type="number" data-testid="field-repeat_penalty" value={draft.repeat_penalty ?? ''} onChange={(e) => change('repeat_penalty', e.target.value === '' ? null : Number(e.target.value))} min={0} step={0.05} placeholder="auto" />
                            </label>
                            <span className={styles.fieldHint}>{ADVANCED_HELP.repeat_penalty}</span>
                        </div>
                    )}
                    {isSupported('context_window', capabilities) && (
                        <div className={styles.advancedField}>
                            <label className={styles.fieldRow}>
                                <span className={styles.fieldLabel}>Context Window</span>
                                <input className={styles.numInput} type="number" data-testid="field-context_window" value={draft.context_window ?? ''} onChange={(e) => change('context_window', e.target.value === '' ? null : Number(e.target.value))} min={1} placeholder={contextPlaceholder} />
                            </label>
                            <span className={styles.fieldHint}>{contextHelp}</span>
                        </div>
                    )}
                    {isSupported('num_predict', capabilities) && (
                    <div className={styles.advancedField}>
                        <label className={styles.fieldRow}>
                            <span className={styles.fieldLabel}>Max Output</span>
                            <input className={styles.numInput} type="number" data-testid="field-num_predict" value={draft.num_predict ?? ''} onChange={(e) => change('num_predict', e.target.value === '' ? null : Number(e.target.value))} min={1} max={capabilities.maxOutputTokens || undefined} step={1} placeholder={maxOutputPlaceholder} />
                        </label>
                        <span className={styles.fieldHint}>{maxOutputHelp}</span>
                    </div>
                    )}
                    <div className={styles.advancedField} data-testid="field-compaction_threshold">
                        <div className={styles.fieldRow}>
                            <span className={styles.fieldLabel}>Compaction</span>
                            <Select
                                className={styles.selectInput}
                                value={draft.compaction_threshold}
                                onChange={(value) => change('compaction_threshold', Number(value))}
                                ariaLabel="Compaction"
                                testId="compaction-threshold-select"
                                options={[
                                    { value: 0.5, label: '50% — Aggressive' },
                                    { value: 0.65, label: '65% — Early' },
                                    { value: 0.75, label: '75% — Standard' },
                                    { value: 0.85, label: '85% — Late' },
                                    { value: 0.9, label: '90% — Maximum' },
                                ]}
                            />
                        </div>
                        <span className={styles.fieldHint}>{ADVANCED_HELP.compaction}</span>
                    </div>
                    {isSupported('think', capabilities) && (
                        <div className={styles.advancedField} data-testid="field-thinking-level">
                            <div className={styles.fieldRow}>
                                <span className={styles.fieldLabel}>
                                    {hasThinkingLevels ? 'Thinking Level' : 'Thinking'}
                                </span>
                                <Select
                                    className={styles.selectInput}
                                    value={thinkingLevelMenu.value}
                                    onChange={setThinkingLevel}
                                    ariaLabel="Thinking level"
                                    testId="thinking-level-select"
                                    options={thinkingLevelMenu.options}
                                />
                            </div>
                            <span className={styles.fieldHint}>
                                {hasThinkingLevels ? ADVANCED_HELP.reasoning_effort : ADVANCED_HELP.think}
                            </span>
                        </div>
                    )}
            </div>
        </>
    );
}
