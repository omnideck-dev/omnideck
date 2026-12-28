import { useCallback, useEffect, useMemo, useState } from 'react';

import { useAppData } from '../contexts/AppData.jsx';
import useLatestRef from '../hooks/useLatestRef.js';
import IntegrationsTab from '../features/integrations/IntegrationsTab.jsx';
import BrandTabs from './primitives/BrandTabs.jsx';
import UnsavedChangesDialog from './primitives/UnsavedChangesDialog.jsx';
import CustomToolsTab from './CustomToolsTab.jsx';
import MemoryTab from './MemoryTab.jsx';
import ProvidersTab from './providers/ProvidersTab.jsx';
import SkillsTab from './skills/SkillsTab.jsx';
import SystemSettings from './SystemSettings.jsx';
import BrowserProfilesSettings from '../features/browser/BrowserProfilesSettings.jsx';
import styles from './SettingsView.module.css';

// Tab registry — tabs own their own data (via context / their own
// hooks), so adding a new tab is just a row here plus the component.
// `feature` gates visibility on a features.* flag.
const ALL_TABS = [
    { id: 'skills', label: 'Skills', Component: SkillsTab },
    { id: 'providers', label: 'Providers', Component: ProvidersTab },
    { id: 'integrations', label: 'Integrations', Component: IntegrationsTab },
    { id: 'memory', label: 'Memory', Component: MemoryTab },
    { id: 'browser', label: 'Browser', Component: BrowserProfilesSettings },
    { id: 'tools', label: 'Custom Tools', Component: CustomToolsTab, feature: 'custom_tools' },
    { id: 'system', label: 'System', Component: SystemSettings },
];

export default function SettingsView({
    initialTab = 'skills',
    initialConnectionId,
    initialSkillId,
    selectionRequest,
    onUnsavedChange,
}) {
    const { features } = useAppData();
    const tabs = useMemo(
        () => ALL_TABS.filter((t) => !t.feature || features[t.feature]),
        [features],
    );
    const [activeTab, setActiveTab] = useState(initialTab);
    const [unsaved, setUnsaved] = useState(null);
    const [pendingLeave, setPendingLeave] = useState(null);
    const leaveCheck = useLatestRef({ unsaved, activeTab });
    const requestTab = useCallback((tab) => {
        const { unsaved: subject, activeTab: current } = leaveCheck.current;
        if (subject && tab !== current) setPendingLeave({ tab, subject });
        else setActiveTab(tab);
    }, [leaveCheck]);
    useEffect(() => requestTab(initialTab), [initialTab, requestTab, selectionRequest]);
    useEffect(() => {
        onUnsavedChange?.(unsaved);
        return () => onUnsavedChange?.(null);
    }, [unsaved, onUnsavedChange]);
    const [connectionId, setConnectionId] = useState(initialConnectionId);
    useEffect(() => setConnectionId(initialConnectionId), [initialConnectionId, selectionRequest]);
    const active = tabs.find((t) => t.id === activeTab) ?? tabs[0];
    const Active = active.Component;
    const [skillsVisited, setSkillsVisited] = useState(initialTab === 'skills');
    useEffect(() => { if (active.id === 'skills') setSkillsVisited(true); }, [active.id]);
    return (
        <div className={styles.page} data-testid="settings-page">
            <BrandTabs
                tabs={tabs}
                activeTab={active.id}
                onTabChange={requestTab}
                ariaLabel="Settings"
                testIdPrefix="settings-tab"
                idBase="settings"
            />
            {pendingLeave && (
                <UnsavedChangesDialog
                    subject={pendingLeave.subject}
                    testIdPrefix="settings-unsaved"
                    onKeep={() => setPendingLeave(null)}
                    onDiscard={() => { setPendingLeave(null); setActiveTab(pendingLeave.tab); }}
                />
            )}
            {(skillsVisited || active.id === 'skills') && <div
                className={active.id === 'skills' ? styles.content : styles.hidden}
                hidden={active.id !== 'skills'}
                id="settings-panel-skills" role="tabpanel" aria-labelledby="settings-tab-skills"
            >
                <SkillsTab initialSkillId={initialSkillId} selectionRequest={selectionRequest}
                    onOpenIntegration={id => { setConnectionId(id); setActiveTab('integrations'); }} />
            </div>}
            {active.id !== 'skills' && <div
                className={styles.content}
                id={`settings-panel-${active.id}`}
                role="tabpanel"
                aria-labelledby={`settings-tab-${active.id}`}
            >
                <Active onUnsavedChange={setUnsaved} initialConnectionId={connectionId} initialSkillId={initialSkillId} selectionRequest={selectionRequest}
                    onOpenIntegration={id => { setConnectionId(id); setActiveTab('integrations'); }} />
            </div>}
        </div>
    );
}
