import { useState, useEffect, useCallback, useMemo } from 'react';
import { useAppData } from '../contexts/AppData.jsx';
import useSettingsSaves from '../hooks/useSettingsSaves.js';
import styles from './SystemSettings.module.css';
import ModelPicker from './ModelPicker.jsx';
import PackageIcon from './icons/PackageIcon';
import EyeIcon from './icons/EyeIcon';
import CompactionIcon from './icons/CompactionIcon';
import ToggleSwitch from './ToggleSwitch.jsx';
import WrenchIcon from './icons/WrenchIcon.jsx';
import DownloadIcon from './icons/DownloadIcon';
import SparkleIcon from './icons/SparkleIcon';
import SoftwareUpdateStatus from './SoftwareUpdateStatus.jsx';
import Select from './primitives/Select.jsx';
import { useToast } from './ToastProvider.jsx';
import { useIsHosted } from '../features/app/OmnideckHost.jsx';
import SpecializedModelOptions, { ROLE_LABELS } from './SpecializedModelOptions.jsx';
import { resolveInferenceCapabilities } from './inference';

const EARLY_ACCESS_STORAGE_KEY = 'omnideck_early_access';
const EARLY_ACCESS_CODE = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'b', 'a'];
const EARLY_ACCESS_ROWS = new Set(['goals_enabled']);

function readEarlyAccess() {
    try {
        return localStorage.getItem(EARLY_ACCESS_STORAGE_KEY) === 'true';
    } catch {
        return false;
    }
}

function useEarlyAccess() {
    const [unlocked, setUnlocked] = useState(readEarlyAccess);
    useEffect(() => {
        let position = 0;
        const onKeyDown = (event) => {
            const key = event.key.length === 1 ? event.key.toLowerCase() : event.key;
            if (key === EARLY_ACCESS_CODE[position]) position += 1;
            else position = key === EARLY_ACCESS_CODE[0] ? 1 : 0;
            if (position < EARLY_ACCESS_CODE.length) return;
            position = 0;
            setUnlocked(true);
            try {
                localStorage.setItem(EARLY_ACCESS_STORAGE_KEY, 'true');
            } catch { /* Storage can be unavailable. */ }
        };
        window.addEventListener('keydown', onKeyDown);
        return () => window.removeEventListener('keydown', onKeyDown);
    }, []);
    return unlocked;
}

const UTILITY_ROLES = ['vision', 'compaction', 'title'];
const INITIAL_SETTINGS = { default_agent: 'omnideck' };

function unsavedSubject(dirtyRoles) {
    const names = UTILITY_ROLES.filter((role) => dirtyRoles[role]).map((role) => ROLE_LABELS[role]);
    if (names.length === 0) return null;
    const last = names.pop();
    return `the ${names.length ? `${names.join(', ')} and ${last}` : last} model settings`;
}

export default function SystemSettings({ onUnsavedChange }) {
    const { providersHook, providerCatalogHook, refreshFeatures } = useAppData();
    const { addToast } = useToast();
    const { providers } = providersHook;
    const [profiles, setProfiles] = useState([]);
    const { settings, setSavedSettings, saveSettings, updateSettings } = useSettingsSaves(INITIAL_SETTINGS);
    const [loading, setLoading] = useState(true);
    const [visionAdvancedOpen, setVisionAdvancedOpen] = useState(false);
    const [compactionAdvancedOpen, setCompactionAdvancedOpen] = useState(false);
    const [titleAdvancedOpen, setTitleAdvancedOpen] = useState(false);
    const [resolvedModels, setResolvedModels] = useState({});
    const [dirtyRoles, setDirtyRoles] = useState({});
    const markRoleDirty = useCallback((role, dirty) => {
        setDirtyRoles((prev) => ({ ...prev, [role]: dirty }));
    }, []);
    const unsaved = unsavedSubject(dirtyRoles);
    useEffect(() => {
        onUnsavedChange?.(unsaved);
        return () => onUnsavedChange?.(null);
    }, [unsaved, onUnsavedChange]);
    // Omnideck run from the command line, or opened in a plain browser, has no
    // installer behind it: there is nothing for these settings to act on, and
    // updating is done with the command line tool instead.
    const hosted = useIsHosted();
    const earlyAccess = useEarlyAccess();
    const showsRow = (key) => !EARLY_ACCESS_ROWS.has(key) || earlyAccess || Boolean(settings[key]);

    useEffect(() => {
        async function init() {
            try {
                const [settingsRes, profilesRes] = await Promise.all([
                    fetch('/api/settings'),
                    fetch('/api/profiles'),
                ]);
                const settingsData = await settingsRes.json();
                const profilesData = await profilesRes.json();
                setSavedSettings(settingsData);
                setProfiles(profilesData);
            } catch {
                // keep defaults on error
            } finally {
                setLoading(false);
            }
        }
        init();
    }, [setSavedSettings]);

    const applySettings = useCallback(async (patch) => {
        const result = await updateSettings(patch);
        if (!result.ok) {
            addToast(result.message, { type: 'error', title: "Couldn't save changes" });
            return;
        }
        if ('custom_apps_enabled' in patch || 'custom_tools_enabled' in patch || 'goals_enabled' in patch) {
            await refreshFeatures();
        }
        if ('aperture_enabled' in patch) {
            providerCatalogHook.refresh?.();
            providersHook.refresh?.();
        }
    }, [addToast, providerCatalogHook, providersHook, refreshFeatures, updateSettings]);

    const updateSetting = useCallback((key, value) => applySettings({ [key]: value }), [applySettings]);

    // Update a (provider, model) pair atomically so they always stay in sync.
    const updateProviderModel = useCallback((role, provider, model, info) => {
        setResolvedModels((prev) => ({ ...prev, [role]: { provider, model, info } }));
        if (settings[`${role}_provider`] === provider && settings[`${role}_model`] === model) return;
        applySettings({
            [`${role}_provider`]: provider || '',
            [`${role}_model`]: model || '',
            [`${role}_think`]: false,
            [`${role}_options`]: {},
        });
    }, [settings, applySettings]);

    const handleModelResolved = useCallback((role, provider, model, info) => {
        setResolvedModels((prev) => ({ ...prev, [role]: { provider, model, info } }));
    }, []);
    const handleVisionResolved = useCallback(
        (provider, model, info) => handleModelResolved('vision', provider, model, info),
        [handleModelResolved],
    );
    const handleCompactionResolved = useCallback(
        (provider, model, info) => handleModelResolved('compaction', provider, model, info),
        [handleModelResolved],
    );
    const handleTitleResolved = useCallback(
        (provider, model, info) => handleModelResolved('title', provider, model, info),
        [handleModelResolved],
    );

    const roleCapabilities = useMemo(() => Object.fromEntries(
        UTILITY_ROLES.map((role) => {
            const provider = settings[`${role}_provider`] || providers[0]?.name || 'ollama';
            const resolved = resolvedModels[role];
            const info = resolved?.provider === provider && resolved?.model === settings[`${role}_model`]
                ? resolved.info
                : null;
            return [role, resolveInferenceCapabilities(provider, info)];
        }),
    ), [providers, resolvedModels, settings]);

    if (loading) return null;

    return (
        <div className={styles.container}>
            {/* Updates — only the desktop application can install one, so this
                whole section is absent when Omnideck is run any other way. */}
            {hosted && (
                <>
                    <div className={styles.sectionLabel}>Updates</div>
                    <div className={styles.settingsGroup} data-testid="updates-settings-group">
                        <SoftwareUpdateStatus />

                        <label className={styles.settingRow} data-testid="automatic-updates-toggle">
                            <div className={styles.settingIcon}>
                                <DownloadIcon />
                            </div>
                            <div className={styles.settingInfo}>
                                <span className={styles.settingTitle}>Install updates automatically</span>
                                <span className={styles.settingDesc}>
                                    Updates install the next time you open omnideck, never while you are working. Turn this off to be asked each time.
                                </span>
                            </div>
                            <ToggleSwitch
                                checked={settings.software_updates_automatic !== false}
                                onChange={(e) => updateSetting('software_updates_automatic', e.target.checked)}
                                aria-label="Install updates automatically"
                            />
                        </label>

                        <label className={styles.settingRow} data-testid="update-notice-toggle">
                            <div className={styles.settingIcon}>
                                <SparkleIcon />
                            </div>
                            <div className={styles.settingInfo}>
                                <span className={styles.settingTitle}>Tell me when an update is ready</span>
                                <span className={styles.settingDesc}>
                                    Turning this off does not stop updates. They keep arriving, and this page is where you will see them.
                                </span>
                            </div>
                            <ToggleSwitch
                                checked={settings.software_updates_notify !== false}
                                onChange={(e) => updateSetting('software_updates_notify', e.target.checked)}
                                aria-label="Tell me when an update is ready"
                            />
                        </label>
                    </div>
                </>
            )}

            {/* Experimental */}
            <div className={styles.sectionLabel}>Experimental</div>
            <div className={styles.settingsGroup} data-testid="experimental-settings-group">
                <label className={styles.settingRow} data-testid="custom-apps-toggle">
                    <div className={styles.settingIcon}>
                        <PackageIcon />
                    </div>
                    <div className={styles.settingInfo}>
                        <span className={styles.settingTitle}>Apps</span>
                        <span className={styles.settingDesc}>
                            Apps let your omnideck agents build and run personalized tools for you. Only use Apps you trust.
                        </span>
                    </div>
                    <ToggleSwitch
                        checked={!!settings.custom_apps_enabled}
                        onChange={(e) => updateSetting('custom_apps_enabled', e.target.checked)}
                        aria-label="Apps"
                    />
                </label>

                <label className={styles.settingRow} data-testid="custom-tools-toggle">
                    <div className={styles.settingIcon}>
                        <WrenchIcon size={16} />
                    </div>
                    <div className={styles.settingInfo}>
                        <span className={styles.settingTitle}>Custom Tools</span>
                        <span className={styles.settingDesc}>
                            The agent can create, save, and run reusable tools.
                        </span>
                    </div>
                    <ToggleSwitch
                        checked={!!settings.custom_tools_enabled}
                        onChange={(e) => updateSetting('custom_tools_enabled', e.target.checked)}
                        aria-label="Custom Tools"
                    />
                </label>

                {showsRow('goals_enabled') && <label className={styles.settingRow} data-testid="goals-toggle">
                    <div className={styles.settingIcon}><i className="bi bi-bullseye" aria-hidden="true" /></div>
                    <div className={styles.settingInfo}>
                        <span className={styles.settingTitle}>Goals</span>
                        <span className={styles.settingDesc}>Give a chat a goal and the agent keeps working on it until it is done, even while you are away. Turning this off stops all goals. Turn it back on and they continue where they left off.</span>
                    </div>
                    <ToggleSwitch checked={!!settings.goals_enabled} onChange={(event) => updateSetting('goals_enabled', event.target.checked)} aria-label="Goals" />
                </label>}
                <label className={styles.settingRow} data-testid="aperture-toggle">
                    <div className={styles.settingIcon}>
                        <i className="bi bi-diagram-3" aria-hidden="true" />
                    </div>
                    <div className={styles.settingInfo}>
                        <span className={styles.settingTitle}>Tailscale Aperture</span>
                        <span className={styles.settingDesc}>
                            Add a Tailscale Aperture gateway as a provider and use the models your organization manages.
                        </span>
                    </div>
                    <ToggleSwitch
                        checked={!!settings.aperture_enabled}
                        onChange={(e) => updateSetting('aperture_enabled', e.target.checked)}
                        aria-label="Tailscale Aperture"
                    />
                </label>

                <div className={styles.groupFootnote}>
                    Experimental features are early access and may change, break, or be removed without notice. Backward compatibility is not guaranteed.
                </div>
            </div>

            {/* Default Agent */}
            <div className={styles.sectionLabel}>Default Agent</div>

            <div className={`${styles.settingRow} ${styles.defaultAgentRow}`}>
                <div className={styles.settingIcon}>
                    <PackageIcon />
                </div>
                <div className={styles.settingInfo}>
                    <span className={styles.settingTitle}>Default Agent</span>
                    <span className={styles.settingDesc}>The agent profile used as the system agent.</span>
                </div>
                <Select
                    className={styles.select}
                    value={settings.default_agent || 'omnideck'}
                    onChange={(value) => updateSetting('default_agent', value)}
                    ariaLabel="Default agent"
                    testId="default-agent-select"
                    options={profiles.map((profile) => ({
                        value: profile.id,
                        label: profile.name,
                    }))}
                />
            </div>

            <div className={styles.sectionLabel}>Utility Models</div>

            <div className={styles.modelDefaults} data-testid="model-defaults-group">
                <section className={styles.modelSetting} data-testid="vision-model-setting">
                    <div className={styles.modelHeader}>
                        <div className={styles.settingIcon}>
                            <EyeIcon size={16} />
                        </div>
                        <div className={styles.settingInfo}>
                            <span className={styles.settingTitle}>Vision</span>
                            <span className={styles.settingDesc}>Image descriptions and screenshot analysis.</span>
                        </div>
                    </div>
                    <div className={styles.modelBody}>
                        <div className={styles.pickerRow} data-testid="vision-model-picker">
                            <ModelPicker
                                providers={providers}
                                selectedProvider={settings.vision_provider || null}
                                selectedModel={settings.vision_model || null}
                                onSelect={(p, m, info) => updateProviderModel('vision', p, m, info)}
                                onModelResolved={handleVisionResolved}
                                placeholder="Choose a vision model…"
                                capability="vision"
                                inline
                            />
                        </div>
                        <SpecializedModelOptions
                            key={`${settings.vision_provider}/${settings.vision_model}`}
                            role="vision"
                            capabilities={roleCapabilities.vision}
                            modelChosen={Boolean(settings.vision_model)}
                            outputCap={settings.utility_output_caps?.vision}
                            options={settings.vision_options}
                            think={!!settings.vision_think}
                            open={visionAdvancedOpen}
                            onToggle={() => setVisionAdvancedOpen((value) => !value)}
                            onSave={saveSettings}
                            onDirtyChange={markRoleDirty}
                        />
                    </div>
                </section>

                <section className={styles.modelSetting} data-testid="compaction-model-setting">
                    <div className={styles.modelHeader}>
                        <div className={styles.settingIcon}>
                            <CompactionIcon />
                        </div>
                        <div className={styles.settingInfo}>
                            <span className={styles.settingTitle}>Compaction</span>
                            <span className={styles.settingDesc}>Summarizes conversation history when context fills up.</span>
                        </div>
                    </div>
                    <div className={styles.modelBody}>
                        <div className={styles.pickerRow} data-testid="compaction-model-picker">
                            <ModelPicker
                                providers={providers}
                                selectedProvider={settings.compaction_provider || null}
                                selectedModel={settings.compaction_model || null}
                                onSelect={(p, m, info) => updateProviderModel('compaction', p, m, info)}
                                onModelResolved={handleCompactionResolved}
                                placeholder="Choose a compaction model…"
                                inline
                            />
                        </div>
                        <SpecializedModelOptions
                            key={`${settings.compaction_provider}/${settings.compaction_model}`}
                            role="compaction"
                            capabilities={roleCapabilities.compaction}
                            modelChosen={Boolean(settings.compaction_model)}
                            outputCap={settings.utility_output_caps?.compaction}
                            options={settings.compaction_options}
                            think={!!settings.compaction_think}
                            open={compactionAdvancedOpen}
                            onToggle={() => setCompactionAdvancedOpen((value) => !value)}
                            onSave={saveSettings}
                            onDirtyChange={markRoleDirty}
                        />
                    </div>
                </section>

                <section className={styles.modelSetting} data-testid="title-model-setting">
                    <div className={styles.modelHeader}>
                        <div className={styles.settingIcon}>
                            <PackageIcon />
                        </div>
                        <div className={styles.settingInfo}>
                            <span className={styles.settingTitle}>Title generation</span>
                            <span className={styles.settingDesc}>Creates a 3–5 word title for each new conversation.</span>
                        </div>
                    </div>
                    <div className={styles.modelBody}>
                        <div className={styles.pickerRow} data-testid="title-model-picker">
                            <ModelPicker
                                providers={providers}
                                selectedProvider={settings.title_provider || null}
                                selectedModel={settings.title_model || null}
                                onSelect={(p, m, info) => updateProviderModel('title', p, m, info)}
                                onModelResolved={handleTitleResolved}
                                placeholder="Choose a title model…"
                                inline
                            />
                        </div>
                        <SpecializedModelOptions
                            key={`${settings.title_provider}/${settings.title_model}`}
                            role="title"
                            capabilities={roleCapabilities.title}
                            modelChosen={Boolean(settings.title_model)}
                            outputCap={settings.utility_output_caps?.title}
                            options={settings.title_options}
                            think={!!settings.title_think}
                            lowestThinkingWhenUnset
                            open={titleAdvancedOpen}
                            onToggle={() => setTitleAdvancedOpen((value) => !value)}
                            onSave={saveSettings}
                            onDirtyChange={markRoleDirty}
                        />
                    </div>
                </section>
            </div>
        </div>
    );
}
