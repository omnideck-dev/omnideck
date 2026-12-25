import { useState } from 'react';

import SettingsView from '../../components/SettingsView.jsx';
import { useReportUnsavedViewChanges } from '../desktop/DesktopViewRuntime.jsx';

export default function SettingsDesktopView({ view }) {
    const target = view.identity?.navigationTarget;
    const [unsaved, setUnsaved] = useState(null);
    useReportUnsavedViewChanges(view.id, unsaved);
    return (
        <SettingsView
            initialTab={target?.tab || 'skills'}
            initialConnectionId={target?.connectionId}
            initialSkillId={target?.skillId}
            selectionRequest={target}
            onUnsavedChange={setUnsaved}
        />
    );
}
