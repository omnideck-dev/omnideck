import { useEffect, useState } from 'react';

export default function useSavedConfirmation(dirty) {
    const [showSaved, setShowSaved] = useState(false);
    useEffect(() => {
        if (dirty) {
            setShowSaved(false);
            return;
        }
        if (!showSaved) return;
        const timer = setTimeout(() => setShowSaved(false), 3000);
        return () => clearTimeout(timer);
    }, [dirty, showSaved]);
    return [showSaved, setShowSaved];
}
