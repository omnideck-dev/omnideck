import { useState } from 'react';

import IconButton from '../../components/primitives/IconButton.jsx';
import { useToast } from '../../components/ToastProvider.jsx';
import { shareFile } from './shareFile.js';

export default function PhoneShareButton({ item, size = 'sm' }) {
    const { addToast } = useToast();
    const [sharing, setSharing] = useState(false);

    const share = async (e) => {
        e.stopPropagation();
        setSharing(true);
        try {
            await shareFile(item);
        } catch (error) {
            addToast(error?.message || 'The file could not be shared.', { type: 'error' });
        } finally {
            setSharing(false);
        }
    };

    return (
        <IconButton
            size={size}
            onClick={share}
            disabled={sharing}
            title="Share"
            aria-label="Share file"
            data-testid="phone-file-share"
        >
            <i className="bi bi-box-arrow-up" aria-hidden="true" />
        </IconButton>
    );
}
