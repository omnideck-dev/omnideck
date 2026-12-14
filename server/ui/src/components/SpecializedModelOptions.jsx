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
    const setOption = (name, value) => onPatch({ [optionKey]: { ...(options || {}), [name]: value } });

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
                    {isSupported('context_window', capabilities) && (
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
                                data-testid={`${role}-option-num_ctx`}
                                onChange={(event) => {
                                    const raw = event.target.value;
                                    setOption('num_ctx', raw === '' ? null : Number(raw));
                                }}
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
                                    setOption('num_predict', raw === '' ? null : Number(raw));
                                }}
                            />
                        </div>
                    )}
                </div>
            )}
        </>
    );
}
