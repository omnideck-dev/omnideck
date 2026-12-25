import IconButton from '../primitives/IconButton.jsx';
import styles from './SkillList.module.css';

function metaText(skill, categories) {
    const granted = skill.tool_categories || [];
    const byId = new Map(categories.map((c) => [c.id, c]));
    const toolCount = granted.reduce((n, id) => n + (byId.get(id)?.tool_count || 0), 0);
    const toolWord = toolCount === 1 ? 'tool' : 'tools';
    return `${toolCount} ${toolWord}`;
}

function SkillItem({ skill, categories, selected, onSelect, onExport }) {
    return (
        <div
            className={`${styles.item} ${selected ? styles.itemActive : ''}`}
            data-testid={`skill-item-${skill.id}`}
        >
            <button
                type="button"
                className={styles.itemBody}
                onClick={() => onSelect(skill.id)}
                aria-current={selected ? 'true' : undefined}
            >
                <span className={styles.name}>{skill.name}</span>
                {skill.description && <span className={styles.desc}>{skill.description}</span>}
                <span className={styles.metaRow}>
                    <span className={styles.metaText}>{metaText(skill, categories)}</span>
                </span>
            </button>
            <IconButton
                className={styles.exportBtn}
                title="Export skill"
                aria-label={`Export ${skill.name}`}
                data-testid={`skill-export-${skill.id}`}
                onClick={() => onExport?.(skill.id)}
            >
                <i className="bi bi-download" />
            </IconButton>
        </div>
    );
}

export default function SkillList({ skills, categories, selectedId, onSelect, onNew, onExport }) {
    return (
        <div className={styles.panel}>
            <div className={styles.header}>
                <span className={styles.headerLabel}>Skills</span>
                <button type="button" className={styles.newBtn} onClick={onNew}>+ New</button>
            </div>
            <div className={styles.list}>
                {skills.map((skill) => (
                    <SkillItem
                        key={skill.id}
                        skill={skill}
                        categories={categories}
                        selected={selectedId === skill.id}
                        onSelect={onSelect}
                        onExport={onExport}
                    />
                ))}
            </div>
        </div>
    );
}
