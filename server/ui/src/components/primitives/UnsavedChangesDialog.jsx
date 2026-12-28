import { useId } from 'react';

import Button from './Button.jsx';
import Modal from './Modal.jsx';
import styles from './UnsavedChangesDialog.module.css';

export default function UnsavedChangesDialog({ subject, testIdPrefix, onKeep, onDiscard }) {
    const titleId = useId();
    return (
        <Modal onClose={onKeep} labelledBy={titleId} testId={`${testIdPrefix}-warning`}>
            <div className={styles.title} id={titleId}>Discard unsaved changes?</div>
            <div className={styles.body}>
                You&rsquo;ve edited {subject}. Leaving now discards those changes.
            </div>
            <div className={styles.actions}>
                <Button variant="ghost" onClick={onKeep} data-testid={`${testIdPrefix}-keep`}>
                    Keep editing
                </Button>
                <Button variant="danger" onClick={onDiscard} data-testid={`${testIdPrefix}-discard`}>
                    Discard changes
                </Button>
            </div>
        </Modal>
    );
}
