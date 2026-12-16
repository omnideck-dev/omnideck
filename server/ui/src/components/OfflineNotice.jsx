import styles from './OfflineNotice.module.css';

/** Connection status shown beside controls that require the server. */
export default function OfflineNotice({ description, className = '' }) {
    return (
        <output
            className={[styles.notice, className].filter(Boolean).join(' ')}
            data-testid="connection-status"
        >
            <i className="bi bi-wifi-off" aria-hidden="true" />
            <strong>Offline</strong>
            <span>{description}</span>
        </output>
    );
}
