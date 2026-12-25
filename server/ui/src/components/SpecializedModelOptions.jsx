import { useEffect, useState } from 'react';

import useSavedConfirmation from '../hooks/useSavedConfirmation.js';
import ChevronRightIcon from './icons/ChevronRightIcon';
import Button from './primitives/Button.jsx';
import Callout from './primitives/Callout.jsx';
import SaveStatus from './primitives/SaveStatus.jsx';
import Select from './primitives/Select.jsx';
import {
    ModelDetailsPending,
    isSupported,
    isUnsetThinkingChoice,
    thinkingMenu,
    wholeTokens,
} from './inference';
import styles from './SystemSettings.module.css';

export const ROLE_LABELS = {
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
    onSave,
    onDirtyChange,
}) {
    const [edits, setEdits] = useState({});
    const [saving, setSaving] = useState(false);
    const [saveError, setSaveError] = useState(null);
    const roleLabel = ROLE_LABELS[role];
    const hasThinkingLevels = capabilities.thinkingLevels.length > 0;
    const thinkingOptionField = capabilities.thinkingControl;
    const stored = { ...options, think };
    const draft = { ...stored, ...edits };
    const isDirty = Object.keys(edits).some((name) => (edits[name] ?? null) !== (stored[name] ?? null));
    const [showSaved, setShowSaved] = useSavedConfirmation(isDirty);
    useEffect(() => {
        onDirtyChange(role, isDirty);
        return () => onDirtyChange(role, false);
    }, [role, isDirty, onDirtyChange]);
    const thinkingLevelMenu = thinkingMenu(
        capabilities,
        draft.think,
        draft[thinkingOptionField],
        { lowestWhenUnset: lowestThinkingWhenUnset },
    );
    const edit = (changes) => setEdits((current) => ({ ...current, ...changes }));
    const setThinkingLevel = (value) => {
        const enabled = !isUnsetThinkingChoice(value);
        edit({
            think: enabled,
            ...(thinkingOptionField && { [thinkingOptionField]: enabled ? value : null }),
        });
    };
    const withWholeTokens = (current) => {
        const next = { ...current };
        if ('num_ctx' in next) next.num_ctx = wholeTokens(next.num_ctx);
        if ('num_predict' in next) next.num_predict = wholeTokens(next.num_predict, capabilities.maxOutputTokens);
        return next;
    };
    const numberField = (name) => ({
        className: styles.numberInput,
        type: 'number',
        step: 1,
        min: 1,
        value: draft[name] ?? '',
        placeholder: 'Auto',
        disabled: saving,
        'data-testid': `${role}-option-${name}`,
        onChange: (event) => {
            const raw = event.target.value;
            edit({ [name]: raw === '' ? null : Number(raw) });
        },
        onBlur: (event) => {
            if (event.target.validity.badInput) event.target.value = '';
            setEdits(withWholeTokens);
        },
    });
    const save = async () => {
        const submitted = withWholeTokens(edits);
        const { think: nextThink, ...nextOptions } = { ...stored, ...submitted };
        setEdits(submitted);
        setSaving(true);
        setSaveError(null);
        const result = await onSave({ [`${role}_think`]: nextThink, [`${role}_options`]: nextOptions });
        setSaving(false);
        if (!result.ok) {
            setSaveError(result.message);
            return;
        }
        setEdits({});
        setShowSaved(true);
    };
    const discard = () => {
        setEdits({});
        setSaveError(null);
    };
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
                disabled={saving}
                aria-expanded={open}
                data-testid={`${role}-advanced-toggle`}
            >
                <ChevronRightIcon className={styles.chev} />
                Model settings
                {!open && isDirty && <SaveStatus className={styles.disclosureStatus} dirty />}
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
                                disabled={saving}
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
                            <input {...numberField('num_ctx')} aria-label={`${roleLabel} context window`} />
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
                                {...numberField('num_predict')}
                                max={capabilities.maxOutputTokens || undefined}
                                aria-label={`${roleLabel} max output`}
                            />
                        </div>
                    )}
                    <div className={isDirty || showSaved || saveError ? styles.saveArea : undefined}>
                        {saveError && (
                            <Callout
                                tone="danger"
                                title="Couldn't save changes"
                                description={saveError}
                                onDismiss={() => setSaveError(null)}
                            />
                        )}
                        <div className={styles.saveActions}>
                            <SaveStatus dirty={isDirty} saved={showSaved} />
                            {isDirty && (
                                <>
                                    <Button variant="ghost" disabled={saving} onClick={discard}>Discard</Button>
                                    <Button variant="filled" loading={saving} loadingLabel="Saving…" onClick={save}>Save</Button>
                                </>
                            )}
                        </div>
                    </div>
                </div>
            )}
        </>
    );
}
