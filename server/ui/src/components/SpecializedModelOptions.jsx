import ChevronRightIcon from './icons/ChevronRightIcon';
import Select from './primitives/Select.jsx';
import {
    isSupported,
    isUnsetThinkingChoice,
    thinkingMenu,
} from './inference';
import styles from './SystemSettings.module.css';

const ROLE_LABELS = {
    vision: 'Vision',
    compaction: 'Compaction',
    title: 'Title',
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
    return (
        <div className={styles.modelDetection} data-testid={`${role}-model-detection`}>
            <i className="bi bi-stars" aria-hidden="true" />
            <span>{[...details, outputDetail].filter(Boolean).join(' · ')}</span>
        </div>
    );
}

export default function SpecializedModelOptions({
    role,
    capabilities,
    outputCap = null,
    options,
    think = false,
    lowestThinkingWhenUnset = false,
    open,
    onToggle,
    onPatch,
}) {
    const optionKey = `${role}_options`;
    const thinkKey = `${role}_think`;
    const roleLabel = ROLE_LABELS[role];
    const hasThinkingLevels = capabilities.thinkingLevels.length > 0;
    const thinkingOptionField = capabilities.thinkingControl;
    const thinkingLevelMenu = thinkingMenu(
        capabilities,
        think,
        options?.[thinkingOptionField],
        { lowestWhenUnset: lowestThinkingWhenUnset },
    );
    const setThinkingLevel = (value) => {
        const enabled = !isUnsetThinkingChoice(value);
        const next = { ...(options || {}) };
        if (thinkingOptionField) {
            next[thinkingOptionField] = enabled ? value : null;
        }
        onPatch({ [thinkKey]: enabled, [optionKey]: next });
    };
    const setMaxOutput = (value) => onPatch({ [optionKey]: { ...(options || {}), num_predict: value } });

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
                    {isSupported('think', capabilities) && (
                        <div className={styles.groupRow} data-testid={`${role}-thinking-level`}>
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
                                value={thinkingLevelMenu.value}
                                onChange={setThinkingLevel}
                                ariaLabel={`${roleLabel} thinking level`}
                                options={thinkingLevelMenu.options}
                            />
                        </div>
                    )}
                    {isSupported('num_predict', capabilities) && (
                        <div className={styles.groupRow}>
                            <div className={styles.settingInfo}>
                                <span className={styles.settingTitle}>Max Output</span>
                                <span className={styles.settingDesc}>
                                    {outputCap
                                        ? `Auto uses ${outputCap.toLocaleString()} tokens, or the model's own limit when it thinks.`
                                        : "Auto uses the model's own limit when it thinks."}
                                </span>
                            </div>
                            <input
                                className={styles.numberInput}
                                type="number"
                                step={1}
                                min={1}
                                max={capabilities.maxOutputTokens || undefined}
                                value={options?.num_predict ?? ''}
                                placeholder="Auto"
                                data-testid={`${role}-option-num_predict`}
                                onChange={(event) => {
                                    const raw = event.target.value;
                                    setMaxOutput(raw === '' ? null : Number(raw));
                                }}
                            />
                        </div>
                    )}
                </div>
            )}
        </>
    );
}
