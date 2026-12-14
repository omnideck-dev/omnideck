import ChevronRightIcon from './icons/ChevronRightIcon';
import Select from './primitives/Select.jsx';
import {
    ModelDetailsPending,
    clampOutputTokens,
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

export default function SpecializedModelOptions({
    role,
    capabilities,
    modelChosen,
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
    const setOption = (name, value) => onPatch({ [optionKey]: { ...(options || {}), [name]: value } });
    const showsThinking = isSupported('think', capabilities);
    const showsContext = isSupported('context_window', capabilities);
    const showsOutput = isSupported('num_predict', capabilities);
    const note = !modelChosen
        ? 'Choose a model to see its settings.'
        : capabilities.detected && !showsThinking && !showsContext && !showsOutput
            ? 'This model has no settings to change here.'
            : null;

    return (
        <>
            <button
                type="button"
                className={`${styles.groupDisclosure} ${open ? styles.groupDisclosureOpen : ''}`}
                onClick={onToggle}
                aria-expanded={open}
                data-testid={`${role}-advanced-toggle`}
            >
                <ChevronRightIcon className={styles.chev} />
                Model settings
            </button>
            {open && (
                <div className={styles.groupBody} data-testid={`${role}-advanced-panel`}>
                    {note && <p className={`${styles.groupNote} ${styles.settingDesc}`}>{note}</p>}
                    {modelChosen && !capabilities.detected && <ModelDetailsPending className={styles.groupNote} />}
                    {showsThinking && (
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
                    {showsContext && (
                        <div className={styles.groupRow}>
                            <div className={styles.settingInfo}>
                                <span className={styles.settingTitle}>Context Window</span>
                                <span className={styles.settingDesc}>
                                    {capabilities.contextWindow
                                        ? `Higher values use more memory. Auto uses the model's full ${capabilities.contextWindow.toLocaleString()} tokens.`
                                        : "This model doesn't report its context size. Enter your server's size."}
                                </span>
                            </div>
                            <input
                                className={styles.numberInput}
                                type="number"
                                step={1}
                                min={1}
                                value={options?.num_ctx ?? ''}
                                placeholder="Auto"
                                aria-label={`${roleLabel} context window`}
                                data-testid={`${role}-option-num_ctx`}
                                onChange={(event) => {
                                    const raw = event.target.value;
                                    setOption('num_ctx', raw === '' ? null : Number(raw));
                                }}
                            />
                        </div>
                    )}
                    {showsOutput && (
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
                                aria-label={`${roleLabel} max output`}
                                data-testid={`${role}-option-num_predict`}
                                onChange={(event) => setOption('num_predict', clampOutputTokens(event.target.value, capabilities))}
                            />
                        </div>
                    )}
                </div>
            )}
        </>
    );
}
