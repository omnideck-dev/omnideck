import { useMemo, useState } from 'react';

import Button from '../../../components/primitives/Button.jsx';
import SearchInput from '../../../components/primitives/SearchInput.jsx';
import { operationDescription, operationTitle } from './operationDisplay.js';
import styles from './OperationPicker.module.css';

function operationGroups(operations, groups) {
    const validOperations = operations.filter(
        operation => operation && typeof operation.id === 'string',
    );
    const byId = new Map(validOperations.map(operation => [operation.id, operation]));
    const assigned = new Set();
    const result = [];

    for (const group of groups || []) {
        const items = (group.operation_ids || [])
            .map(operationId => byId.get(operationId))
            .filter(operation => operation && !assigned.has(operation.id));
        if (items.length === 0) continue;
        items.forEach(operation => assigned.add(operation.id));
        result.push({ id: group.id, title: group.title, operations: items });
    }

    const ungrouped = validOperations.filter(operation => !assigned.has(operation.id));
    if (ungrouped.length > 0) {
        result.push({
            id: groups?.length ? '__ungrouped__' : '__tools__',
            title: groups?.length ? 'Other tools' : 'Tools',
            operations: ungrouped,
        });
    }
    return result;
}

export default function OperationPicker({
    operations = [],
    groups = [],
    selectedIds,
    onChange,
    disabled = false,
    scrollMode = 'page',
    collapsible = false,
    embedded = false,
}) {
    const [query, setQuery] = useState('');
    const [collapsed, setCollapsed] = useState(new Set());
    const [searchCollapsed, setSearchCollapsed] = useState(new Set());
    const validOperations = useMemo(
        () => operations.filter(operation => operation && typeof operation.id === 'string'),
        [operations],
    );
    const selectableOperations = useMemo(
        () => validOperations.filter(operation => !operation.unavailable_reason),
        [validOperations],
    );
    const operationIds = useMemo(
        () => new Set(selectableOperations.map(operation => operation.id)),
        [selectableOperations],
    );
    const selected = useMemo(
        () => new Set((selectedIds || []).filter(operationId => operationIds.has(operationId))),
        [operationIds, selectedIds],
    );
    const grouped = useMemo(
        () => operationGroups(validOperations, groups),
        [validOperations, groups],
    );
    const normalizedQuery = query.trim().toLowerCase();
    const visibleGroups = useMemo(() => grouped.map(group => ({
        ...group,
        operations: group.operations.filter(operation => !normalizedQuery
            || operationTitle(operation).toLowerCase().includes(normalizedQuery)
            || operationDescription(operation).toLowerCase().includes(normalizedQuery)),
    })).filter(group => group.operations.length > 0), [grouped, normalizedQuery]);

    const emit = (next) => onChange?.([...next].sort());
    const setOperation = (operationId, enabled) => {
        const next = new Set(selected);
        if (enabled) next.add(operationId);
        else next.delete(operationId);
        emit(next);
    };
    const setGroup = (groupOperations, enabled) => {
        const next = new Set(selected);
        for (const operation of groupOperations) {
            if (!operationIds.has(operation.id)) continue;
            if (enabled) next.add(operation.id);
            else next.delete(operation.id);
        }
        emit(next);
    };

    return (
        <div
            className={`${styles.picker} ${scrollMode === 'contained' ? styles.pickerContained : ''} ${embedded ? styles.pickerEmbedded : ''}`}
            data-testid="integration-operation-picker"
        >
            <div className={styles.toolbar}>
                <SearchInput
                    className={styles.search}
                    value={query}
                    onChange={value => {
                        setQuery(value);
                        // Reveal results for a new query without changing the unfiltered layout.
                        setSearchCollapsed(new Set());
                    }}
                    placeholder="Search tools"
                    ariaLabel="Search tools"
                    testId="integration-tools-search"
                    clearable={false}
                    disabled={disabled}
                />
                <Button
                    type="button"
                    variant="ghost"
                    onClick={() => emit(new Set(operationIds))}
                    disabled={disabled || selectableOperations.length === 0}
                    data-testid="integration-tools-enable-all"
                >
                    Select all
                </Button>
                <Button
                    type="button"
                    variant="ghost"
                    onClick={() => emit(new Set())}
                    disabled={disabled || selected.size === 0}
                    data-testid="integration-tools-clear"
                >
                    Deselect all
                </Button>
                <span className={styles.total}>
                    {selected.size} of {selectableOperations.length} selected
                </span>
            </div>

            <div className={styles.groups}>
                {visibleGroups.map(group => {
                    const selectableCount = group.operations.filter(operation => operationIds.has(operation.id)).length;
                    const selectedCount = group.operations.filter(
                        operation => selected.has(operation.id),
                    ).length;
                    const allSelected = selectableCount > 0 && selectedCount === selectableCount;
                    const expanded = !collapsible || !(normalizedQuery ? searchCollapsed : collapsed).has(group.id);
                    return (
                        <section className={styles.group} key={group.id}>
                            <div className={styles.groupHeading}>
                            <label className={`${styles.groupHeader} ${collapsible ? styles.groupSelection : ''}`}>
                                <input
                                    type="checkbox"
                                    className={styles.srOnly}
                                    ref={(node) => { if (node) node.indeterminate = !allSelected && selectedCount > 0; }}
                                    checked={allSelected}
                                    aria-label={collapsible ? `Select all in ${group.title}` : undefined}
                                    onChange={() => setGroup(group.operations, !allSelected)}
                                    disabled={disabled || selectableCount === 0}
                                    data-testid={`integration-tool-group-${group.id}`}
                                />
                                <span className={`${styles.groupCheck} ${selectedCount > 0 ? styles.groupCheckSelected : ''}`} aria-hidden="true">
                                    {allSelected ? <i className="bi bi-check-lg" />
                                        : selectedCount > 0 ? <i className="bi bi-dash-lg" /> : null}
                                </span>
                                {!collapsible && <>
                                    <span className={styles.groupTitle}>{group.title}</span>
                                    <span className={styles.groupCount}>{selectedCount} of {selectableCount}</span>
                                </>}
                            </label>
                            {collapsible && (
                                <button type="button" className={styles.groupToggle} aria-expanded={expanded}
                                    onClick={() => (normalizedQuery ? setSearchCollapsed : setCollapsed)(current => {
                                        const next = new Set(current);
                                        if (next.has(group.id)) next.delete(group.id);
                                        else next.add(group.id);
                                        return next;
                                    })}>
                                    <span className={styles.groupTitle}>{group.title}</span>
                                    <span className={styles.groupCount}>{selectedCount} of {selectableCount}</span>
                                    <i className={`bi bi-chevron-${expanded ? 'up' : 'down'}`} aria-hidden="true" />
                                </button>
                            )}
                            </div>
                            <div hidden={!expanded}>
                            {group.operations.map(operation => (
                                <label className={`${styles.operation} ${operation.unavailable_reason ? styles.unavailable : ''}`} key={operation.id}>
                                    <input
                                        type="checkbox"
                                        checked={selected.has(operation.id)}
                                        onChange={event => setOperation(operation.id, event.target.checked)}
                                        disabled={disabled || !!operation.unavailable_reason}
                                        data-testid={`integration-tool-${operation.id}`}
                                    />
                                    <span>
                                        <span className={styles.operationTitle}>{operationTitle(operation)}</span>
                                        {operation.unavailable_reason && (
                                            <span className={styles.unavailableReason}>
                                                <i className="bi bi-exclamation-triangle" aria-hidden="true" />
                                                {operation.unavailable_reason}
                                            </span>
                                        )}
                                        {operationDescription(operation) && (
                                            <span className={styles.operationDescription}>{operationDescription(operation)}</span>
                                        )}
                                    </span>
                                </label>
                            ))}
                            </div>
                        </section>
                    );
                })}
                {visibleGroups.length === 0 && (
                    <div className={styles.noResults}>No tools match “{query}”.</div>
                )}
            </div>
        </div>
    );
}

export { operationGroups };
