import { useState } from 'react';

import AgentsView from '../../components/agents/AgentsView.jsx';
import { useReportUnsavedViewChanges } from '../desktop/DesktopViewRuntime.jsx';
import { useDesktopNavigationCommands } from '../navigation/DesktopNavigation.jsx';

export default function AgentsDesktopView({ view }) {
    const { openSettings } = useDesktopNavigationCommands();
    const [unsaved, setUnsaved] = useState(null);
    useReportUnsavedViewChanges(view.id, unsaved);
    return (
        <AgentsView
            onOpenIntegration={(connectionId) => openSettings('integrations', { connectionId })}
            onOpenSkill={(skillId) => openSettings('skills', { skillId })}
            onUnsavedChange={setUnsaved}
        />
    );
}
