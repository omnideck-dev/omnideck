import { useState } from 'react';
import Button from '../../components/primitives/Button.jsx';
import IconButton from '../../components/primitives/IconButton.jsx';
import TextArea from '../../components/primitives/TextArea.jsx';
import { plural } from './goalStatus.js';
import styles from './GoalQuestions.module.css';

const MAX_ANSWER_HEIGHT_PX = 120;

function sendLabel(answered, total) {
    if (total <= 1) return 'Send answer';
    if (!answered) return 'Send answers';
    if (answered < total) return `Send ${answered} of ${total} answers`;
    return `Send ${total} answers`;
}

export default function GoalQuestions({ state, disabled, paused, onSend }) {
    const { current, questions, questionSet, select, text, setAnswer, pickChoice, advance, step, choice, drafted, canSend, staleQuestions, answers } = state;
    const [hidden, setHidden] = useState('');
    if (!current) return null;
    const draftCount = answers.length ? ` · ${answers.length} ${answers.length === 1 ? 'answer' : 'answers'} drafted` : '';
    if (hidden === questionSet) return <div className={styles.collapsed}>
        <span>{plural(questions.length, 'question')} for you{draftCount}</span>
        <Button variant="ghost" aria-label="Show goal questions" onClick={() => setHidden('')}>Show</Button>
    </div>;
    const several = questions.length > 1;
    const stale = staleQuestions.some((question) => question.id === current.id);
    const allDrafted = questions.every((question) => drafted(question.id));
    const lastToAnswer = questions.every((question) => question.id === current.id || drafted(question.id));
    const onAnswerKeyDown = (e) => {
        if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
        e.preventDefault();
        if (disabled || !drafted(current.id) || advance()) return;
        if (canSend) onSend();
    };
    return <section className={styles.questions} aria-label="Goal questions">
        <div className={styles.heading}>
            {several ? <span className={styles.tabs} role="group" aria-label="Questions">
                {questions.map((question, position) => {
                    const name = question.label || `Question ${position + 1}`;
                    const done = drafted(question.id);
                    return <button key={question.id} type="button"
                        className={[styles.tab, done && styles.drafted, question.id === current.id && styles.current].filter(Boolean).join(' ')}
                        aria-label={`${name}${done ? ', answer drafted' : ''}`}
                        aria-current={question.id === current.id ? 'true' : undefined}
                        title={question.question}
                        onClick={() => select(question.id)}>
                        {done && <i className="bi bi-check2" aria-hidden="true" />}
                        <span className={styles.tabLabel}>{name}</span>
                    </button>;
                })}
            </span> : <span className={styles.single}><i className="bi bi-chat-left-text" aria-hidden="true" /> Question for you</span>}
            <span className={styles.navigation}>
                {several && <>
                    <IconButton aria-label="Previous question" disabled={disabled} onClick={() => step(-1)}><i className="bi bi-chevron-left" aria-hidden="true" /></IconButton>
                    <IconButton aria-label="Next question" disabled={disabled} onClick={() => step(1)}><i className="bi bi-chevron-right" aria-hidden="true" /></IconButton>
                </>}
                <Button variant="ghost" onClick={() => setHidden(questionSet)}>Hide</Button>
            </span>
        </div>
        <p id="goal-current-question" className={styles.question}>{current.question}</p>
        {current.choices.length > 0 && <div className={styles.choices}>{current.choices.map((option) => <Button key={option} wrap
            variant={choice === option ? 'filled' : 'outline'} disabled={disabled} aria-pressed={choice === option}
            onClick={() => pickChoice(option)}>{option}</Button>)}</div>}
        <TextArea className={styles.answer} rows={1} maxHeight={MAX_ANSWER_HEIGHT_PX} value={text} disabled={disabled}
            aria-label="Your answer" aria-describedby="goal-current-question"
            placeholder={current.choices.length ? 'Or type your own answer' : 'Type your answer'}
            enterKeyHint={lastToAnswer ? 'send' : 'next'}
            onChange={(e) => setAnswer(e.target.value)} onKeyDown={onAnswerKeyDown} />
        {stale && <p className={styles.notice} role="status">The question changed. Edit your draft or pick a choice to confirm your answer.</p>}
        {!stale && staleQuestions.length > 0 && <div className={styles.review}>
            <p className={styles.notice} role="status">Another drafted answer needs review because its question changed.</p>
            <Button variant="ghost" onClick={() => select(staleQuestions[0].id)}>Review answer</Button>
        </div>}
        {paused && <p className={styles.notice}>Your answers will be saved. The goal stays paused until you resume it.</p>}
        <div className={styles.footer}>
            <span className={styles.hint}>{allDrafted || !several ? 'Press Enter to send' : 'Press Enter to save and go to the next question'}</span>
            <Button type="button" variant="filled" disabled={disabled || !canSend} onClick={onSend}>{sendLabel(answers.length, questions.length)}</Button>
        </div>
    </section>;
}
