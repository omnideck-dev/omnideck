import { useState } from 'react';

import SettingsView from '../../components/SettingsView.jsx';
import { useUnsavedViewChanges } from '../desktop/DesktopViewCloseGuard.jsx';

export default function SettingsDesktopView({ view }) {
    const target = view.identity?.navigationTarget;
    const [unsaved, setUnsaved] = useState(null);
    useUnsavedViewChanges(view.id, unsaved);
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
