import {
    createContext,
    useCallback,
    useContext,
    useEffect,
    useMemo,
    useRef,
    useState,
} from 'react';

import UnsavedChangesDialog from '../../components/primitives/UnsavedChangesDialog.jsx';

const DesktopViewCloseGuardContext = createContext(null);

function useDesktopViewCloseGuard() {
    const guard = useContext(DesktopViewCloseGuardContext);
    if (guard === null) {
        throw new Error('Desktop view close hooks must be used within DesktopViewCloseGuardProvider');
    }
    return guard;
}

export function DesktopViewCloseGuardProvider({ children }) {
    const unsavedByViewId = useRef(new Map());
    const [pendingClose, setPendingClose] = useState(null);

    const setUnsaved = useCallback((viewId, subject) => {
        if (subject) unsavedByViewId.current.set(viewId, subject);
        else unsavedByViewId.current.delete(viewId);
    }, []);
    const confirmViewClose = useCallback((viewIds, close) => {
        const unsavedViewId = viewIds.find((viewId) => unsavedByViewId.current.has(viewId));
        if (!unsavedViewId) {
            close();
            return;
        }
        setPendingClose({ subject: unsavedByViewId.current.get(unsavedViewId), close });
    }, []);
    const guard = useMemo(() => ({ setUnsaved, confirmViewClose }), [setUnsaved, confirmViewClose]);

    return (
        <DesktopViewCloseGuardContext.Provider value={guard}>
            {children}
            {pendingClose && (
                <UnsavedChangesDialog
                    subject={pendingClose.subject}
                    testIdPrefix="view-unsaved"
                    onKeep={() => setPendingClose(null)}
                    onDiscard={() => { setPendingClose(null); pendingClose.close(); }}
                />
            )}
        </DesktopViewCloseGuardContext.Provider>
    );
}

export function useConfirmViewClose() {
    return useDesktopViewCloseGuard().confirmViewClose;
}

export function useUnsavedViewChanges(viewId, subject) {
    const { setUnsaved } = useDesktopViewCloseGuard();
    useEffect(() => {
        setUnsaved(viewId, subject);
        return () => setUnsaved(viewId, null);
    }, [setUnsaved, subject, viewId]);
}
