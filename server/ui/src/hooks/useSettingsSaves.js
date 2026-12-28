import { useCallback, useMemo, useRef, useState } from 'react';

async function sendPatch(patch) {
    try {
        const res = await fetch('/api/settings', {
            method: 'PUT',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(patch),
        });
        if (!res.ok) return { ok: false, message: 'Your changes could not be saved. Try again.' };
        return { ok: true, settings: await res.json() };
    } catch {
        return { ok: false, message: 'Your changes could not be saved. Check your connection and try again.' };
    }
}

export default function useSettingsSaves(initialSettings) {
    const [savedSettings, setSavedSettings] = useState(initialSettings);
    const [pendingPatches, setPendingPatches] = useState([]);
    const lastRequest = useRef(Promise.resolve());

    const settings = useMemo(
        () => Object.assign({}, savedSettings, ...pendingPatches),
        [savedSettings, pendingPatches],
    );

    const saveSettings = useCallback((patch) => {
        const request = lastRequest.current.then(async () => {
            const result = await sendPatch(patch);
            if (result.ok) setSavedSettings(result.settings);
            return result;
        });
        lastRequest.current = request;
        return request;
    }, []);

    const updateSettings = useCallback(async (patch) => {
        setPendingPatches((current) => [...current, patch]);
        const result = await saveSettings(patch);
        setPendingPatches((current) => current.filter((pending) => pending !== patch));
        return result;
    }, [saveSettings]);

    return { settings, setSavedSettings, saveSettings, updateSettings };
}
