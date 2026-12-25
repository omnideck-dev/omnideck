import { createContext, useContext } from 'react';

const FileControlsContext = createContext(null);

export function FileControlsProvider({ controls, children }) {
    return (
        <FileControlsContext value={controls}>
            {children}
        </FileControlsContext>
    );
}

export function useFileControls() {
    return useContext(FileControlsContext);
}
