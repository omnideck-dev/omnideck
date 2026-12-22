import { useState, useEffect, useRef, useMemo } from 'react';
import useLatestRef from '../../hooks/useLatestRef.js';
import RunDetail from './RunDetail.jsx';
import TaskDetail from './TaskDetail.jsx';
import { StatusIcon, formatTime, formatDuration, formatCron } from './routineUtils.jsx';
import Button from '../primitives/Button.jsx';
import ConfirmButton from '../primitives/ConfirmButton.jsx';
import styles from './RoutineView.module.css';

export default function RoutineView({ routine, onBack, onDeleteRoutine, onDeleteRun, onPauseRoutine, onResumeRoutine, onTriggerRoutine, fetchDetail }) {
    const [detail, setDetail] = useState(null);
    const [tab, setTab] = useState('runs');
    const [selectedRunId, setSelectedRunId] = useState(null);
    const [selectedTaskId, setSelectedTaskId] = useState(null);
    const lastDetailJson = useRef('');
    const selectedRunRef = useLatestRef(selectedRunId);
    const selectedTaskRef = useLatestRef(selectedTaskId);

    useEffect(() => {
        let active = true;
        const load = async () => {
            const data = await fetchDetail();
            if (!active) return;
            const json = JSON.stringify(data);
            if (json !== lastDetailJson.current) {
                lastDetailJson.current = json;
                setDetail(data);
            }
            if (data.runs?.length && !selectedRunRef.current) {
                setSelectedRunId(data.runs[data.runs.length - 1].id);
            }
            if (data.tasks?.length && !selectedTaskRef.current) {
                setSelectedTaskId(data.tasks[0].id);
            }
        };
        load();
        const id = setInterval(load, 5000);
        return () => { active = false; clearInterval(id); };
    }, [routine.id]);

    // Clear stale selectedRunId when the selected run disappears from polled data
    const runIds = detail?.runs?.map(r => r.id);
    const validSelectedRunId = runIds && selectedRunId && !runIds.includes(selectedRunId) ? null : selectedRunId;
    if (validSelectedRunId !== selectedRunId) setSelectedRunId(validSelectedRunId);

    const selectedRun = detail?.runs?.find(r => r.id === validSelectedRunId);
    const selectedTask = detail?.tasks?.find(t => t.id === selectedTaskId);
    const isActive = routine.status === 'active';

    const taskMap = useMemo(
        () => Object.fromEntries((detail?.tasks || []).map(t => [t.id, t])),
        [detail?.tasks],
    );

    return (
        <div className={styles.container}>
            {/* Header */}
            <div className={styles.header}>
                <div className={styles.backRow}>
                    <button type="button" className={styles.backBtn} onClick={onBack}>&larr; Routines</button>
                </div>
                <div className={styles.titleRow}>
                    <StatusIcon status={routine.status} size={12} />
                    <span className={styles.title}>{routine.description}</span>
                    {routine.cron && (
                        <span className={styles.cronBadge}>
                            {formatCron(routine.cron)}
                            {routine.timezone && <span className={styles.tzSuffix}>{routine.timezone}</span>}
                        </span>
                    )}
                    <div className={styles.actions}>
                        <Button variant="filled" onClick={() => onTriggerRoutine(routine.id)}>Run now</Button>
                        {isActive ? (
                            <Button onClick={() => onPauseRoutine(routine.id)}>Pause</Button>
                        ) : (
                            <Button onClick={() => onResumeRoutine(routine.id)}>Resume</Button>
                        )}
                        <ConfirmButton
                            label="Delete"
                            confirmLabel="Confirm?"
                            busyLabel="Deleting…"
                            title="Delete this routine"
                            onConfirm={() => { onDeleteRoutine(routine.id); onBack(); }}
                        />
                    </div>
                </div>
            </div>

            <div className={styles.body}>
                {/* Left pane with tabs */}
                <div className={styles.leftPane}>
                    <div className={styles.tabBar}>
                        <button
                            type="button"
                            className={`${styles.tab} ${tab === 'runs' ? styles.tabActive : ''}`}
                            onClick={() => setTab('runs')}
                        >Runs</button>
                        <button
                            type="button"
                            className={`${styles.tab} ${tab === 'tasks' ? styles.tabActive : ''}`}
                            onClick={() => setTab('tasks')}
                        >Tasks</button>
                    </div>

                    <div className={styles.tabContent}>
                        {tab === 'runs' && (
                            <>
                                {detail?.runs?.slice().reverse().map(run => (
                                    <div
                                        key={run.id}
                                        className={`${styles.runItem} ${run.id === validSelectedRunId ? styles.selected : ''}`}
                                    >
                                        <button
                                            type="button"
                                            className={styles.runSelect}
                                            onClick={() => setSelectedRunId(run.id)}
                                            aria-current={run.id === validSelectedRunId ? 'true' : undefined}
                                        >
                                            <StatusIcon status={run.status} />
                                            <span className={styles.runInfo}>
                                                <span className={styles.runLabel}>Run #{run.run_number}</span>
                                                <span className={styles.runTime}>
                                                    {formatTime(run.created_at)}
                                                    {run.status === 'running' ? ' \u00B7 running' : ''}
                                                    {run.completed_at ? ` \u00B7 ${formatDuration(run.started_at, run.completed_at)}` : ''}
                                                    {run.status === 'failed' ? ' \u00B7 failed' : ''}
                                                </span>
                                            </span>
                                        </button>
                                        <button
                                            type="button"
                                            className={styles.deleteRunBtn}
                                            title="Delete run"
                                            onClick={() => onDeleteRun(run.id)}
                                        >&times;</button>
                                    </div>
                                ))}
                                {(!detail?.runs || detail.runs.length === 0) && (
                                    <div className={styles.emptyMsg}>No runs yet</div>
                                )}
                            </>
                        )}

                        {tab === 'tasks' && (
                            <>
                                {detail?.tasks?.map((task, i) => (
                                    <button
                                        type="button"
                                        key={task.id}
                                        className={`${styles.taskDefItem} ${task.id === selectedTaskId ? styles.selected : ''}`}
                                        onClick={() => setSelectedTaskId(task.id)}
                                        aria-current={task.id === selectedTaskId ? 'true' : undefined}
                                    >
                                        <span className={styles.taskNum}>{i + 1}</span>
                                        <span className={styles.taskDefInfo}>
                                            <span className={styles.taskDefHeader}>
                                                <span className={styles.taskDefName}>{task.description}</span>
                                                <span className={styles.agentBadge}>{task.agent_profile_name || '—'}</span>
                                            </span>
                                            {task.depends_on?.length > 0 ? (
                                                <span className={styles.taskDefMeta}>
                                                    <span className={styles.depArrow}>&larr;</span>
                                                    {task.depends_on.map((depId, j) => (
                                                        <span key={depId}>
                                                            {j > 0 && ', '}
                                                            <span className={styles.depName}>{taskMap[depId]?.description || depId}</span>
                                                        </span>
                                                    ))}
                                                </span>
                                            ) : (
                                                <span className={styles.taskDefMeta}>No dependencies</span>
                                            )}
                                        </span>
                                    </button>
                                ))}
                                {(!detail?.tasks || detail.tasks.length === 0) && (
                                    <div className={styles.emptyMsg}>No tasks defined</div>
                                )}
                            </>
                        )}
                    </div>
                </div>

                {/* Right pane: detail for selected item */}
                <div className={styles.detailPane}>
                    {tab === 'runs' && (
                        selectedRun
                            ? <RunDetail run={selectedRun} tasks={detail?.tasks} />
                            : <div className={styles.placeholder}>Select a run</div>
                    )}
                    {tab === 'tasks' && (
                        selectedTask
                            ? <TaskDetail task={selectedTask} taskMap={taskMap} />
                            : <div className={styles.placeholder}>Select a task</div>
                    )}
                </div>
            </div>
        </div>
    );
}
