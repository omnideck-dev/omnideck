import styles from './inference.module.css';
import InferenceAdvanced from './InferenceAdvanced.jsx';

export default function InferenceSettings({ draft, capabilities, onFieldChange }) {
    return (
        <section className={styles.section}>
            <InferenceAdvanced
                draft={draft}
                capabilities={capabilities}
                onChange={onFieldChange}
            />
        </section>
    );
}
