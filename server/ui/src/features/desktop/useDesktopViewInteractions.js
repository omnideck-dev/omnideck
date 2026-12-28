import { useCallback, useMemo, useState } from 'react';

import { useAppEffectDispatch } from '../app/AppEffects.jsx';
import { APP_EFFECT_TYPES } from '../app/appEffectTypes.js';
import { createDesktopViewActions } from './desktopViewActions.js';
import { useUnsavedViewSubjects } from './DesktopViewRuntime.jsx';

const SUBJECT_LIST = new Intl.ListFormat('en', { type: 'conjunction' });

/**
 * Coordinates generic View gestures and lifecycle effects.
 *
 * Selection and placement mutate Desktop Layout directly. The focused View is
 * therefore also the application location; no navigation writeback is needed.
 */
export default function useDesktopViewInteractions({
    desktopLayout,
}) {
    const dispatchAppEffect = useAppEffectDispatch();
    const unsavedSubjects = useUnsavedViewSubjects();
    const [pendingClose, setPendingClose] = useState(null);
    const { model, commands } = desktopLayout;

    const handleSelectView = useCallback((tabGroupId, viewId) => {
        commands.selectView(tabGroupId, viewId);
    }, [commands.selectView]);

    const closeManagedViews = useCallback(({ viewIds, tabGroupId, activateViewId }) => {
        const views = viewIds
            .map((viewId) => model.openViewsById[viewId])
            .filter(Boolean);
        if (!views.length) return;
        // Effect delivery is synchronous, so feature cascades observe the
        // descriptors before layout removes them.
        dispatchAppEffect({
            type: APP_EFFECT_TYPES.DESKTOP_VIEWS_CLOSING,
            payload: { views },
        });
        commands.closeViews(views.map((view) => view.id));
        if (activateViewId && model.openViewsById[activateViewId]) {
            commands.selectView(tabGroupId, activateViewId);
        }
    }, [commands.closeViews, commands.selectView, dispatchAppEffect, model.openViewsById]);

    const requestClose = useCallback((request) => {
        const subjects = unsavedSubjects(request.viewIds);
        if (subjects.length) {
            setPendingClose({ ...request, subject: SUBJECT_LIST.format(subjects) });
        } else {
            closeManagedViews(request);
        }
    }, [closeManagedViews, unsavedSubjects]);

    const keepPendingViews = useCallback(() => setPendingClose(null), []);
    const discardPendingViews = useCallback(() => {
        setPendingClose(null);
        closeManagedViews(pendingClose);
    }, [closeManagedViews, pendingClose]);

    const handleCloseView = useCallback((tabGroupId, viewId) => {
        requestClose({ viewIds: [viewId], tabGroupId, activateViewId: null });
    }, [requestClose]);

    const handleMoveView = useCallback((viewId, targetTabGroupId) => {
        const view = model.openViewsById[viewId];
        if (!view) return;
        commands.moveView(viewId, targetTabGroupId);
    }, [commands.moveView, model.openViewsById]);

    const handleFloatView = useCallback((viewId) => {
        const view = model.openViewsById[viewId];
        if (!view) return;
        commands.floatView(viewId);
    }, [commands.floatView, model.openViewsById]);

    const handleEnterFullscreen = useCallback((viewId) => {
        const view = model.openViewsById[viewId];
        if (!view) return;
        commands.enterFullscreen(viewId);
    }, [commands.enterFullscreen, model.openViewsById]);

    const handleCloseOtherViews = useCallback((tabGroupId, keepViewId) => {
        const tabGroup = model.tabGroups[tabGroupId];
        const viewIds = tabGroup.viewIds.filter(
            (viewId) => (
                viewId !== keepViewId
                && model.openViewsById[viewId]?.closable !== false
            ),
        );
        requestClose({ viewIds, tabGroupId, activateViewId: keepViewId });
    }, [requestClose, model.openViewsById, model.tabGroups]);

    const handleCloseViewsToRight = useCallback((tabGroupId, viewId) => {
        const tabGroup = model.tabGroups[tabGroupId];
        const viewIndex = tabGroup.viewIds.indexOf(viewId);
        if (viewIndex < 0) return;
        const viewIds = tabGroup.viewIds
            .slice(viewIndex + 1)
            .filter(
                (candidateId) => (
                    model.openViewsById[candidateId]?.closable !== false
                ),
            );
        const activateViewId = viewIds.includes(tabGroup.activeViewId)
            ? viewId
            : null;
        requestClose({ viewIds, tabGroupId, activateViewId });
    }, [requestClose, model.openViewsById, model.tabGroups]);

    const viewActionCommands = useMemo(() => ({
        moveView: handleMoveView,
        floatView: handleFloatView,
        enterFullscreen: handleEnterFullscreen,
        requestViewAction: (actionId, view) => dispatchAppEffect({
            type: APP_EFFECT_TYPES.DESKTOP_VIEW_ACTION_REQUESTED,
            payload: {
                actionId,
                view,
            },
        }),
        closeView: handleCloseView,
        closeOtherViews: handleCloseOtherViews,
        closeViewsToRight: handleCloseViewsToRight,
    }), [
        dispatchAppEffect,
        handleCloseOtherViews,
        handleCloseView,
        handleCloseViewsToRight,
        handleEnterFullscreen,
        handleFloatView,
        handleMoveView,
    ]);
    const getViewActions = useCallback((view, tabGroupId, options = {}) => (
        createDesktopViewActions({
            view,
            tabGroupId,
            tabGroup: tabGroupId ? model.tabGroups[tabGroupId] : null,
            floating: options.floating,
            commands: viewActionCommands,
        })
    ), [model.tabGroups, viewActionCommands]);

    return {
        getViewActions,
        handleCloseView,
        handleSelectView,
        pendingClose,
        keepPendingViews,
        discardPendingViews,
    };
}
