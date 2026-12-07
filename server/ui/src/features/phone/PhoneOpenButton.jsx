import IconButton from '../../components/primitives/IconButton.jsx';
import { openFile } from './openFile.js';

export default function PhoneOpenButton({ item, size = 'sm' }) {
    return (
        <IconButton
            size={size}
            onClick={(e) => { e.stopPropagation(); openFile(item); }}
            title="Open in browser"
            aria-label="Open in browser"
            data-testid="phone-file-open"
        >
            <i className="bi bi-box-arrow-up-right" aria-hidden="true" />
        </IconButton>
    );
}
