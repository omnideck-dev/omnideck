import styles from './SaveStatus.module.css';

export default function SaveStatus({ dirty, saved = false, className = '', children }) {
    const tone = dirty ? styles.pending : saved ? styles.saved : styles.idle;
    return (
        <output className={`${styles.status} ${tone} ${className}`}>
            {dirty
                ? <><i className="bi bi-circle-fill" aria-hidden="true" />Unsaved changes</>
                : saved
                    ? <span className={styles.confirmation}><i className="bi bi-check2" aria-hidden="true" />Changes saved</span>
                    : children}
        </output>
    );
}
