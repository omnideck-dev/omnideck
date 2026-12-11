import { useEffect, useState } from 'react';
import { isGoalOpen, unansweredQuestions } from './goalStatus.js';

export const DRAFT_PREFIX = 'omnideck_goal_answers:';

export function draftKey(conversationId, goalId) {
    return `${DRAFT_PREFIX}${conversationId}:${goalId || ''}`;
}

function readDrafts(key, questions) {
    let drafts;
    try { drafts = JSON.parse(localStorage.getItem(key) || '{}'); } catch { return {}; }
    const current = Object.fromEntries(questions.map((question) => [question.id, question.revision]));
    return Object.fromEntries(Object.entries(drafts).filter(([id, draft]) => current[id] === draft?.revision));
}

function draftAnswer(draft) {
    return (draft?.text?.trim() || draft?.choice || '').trim();
}

const NO_IDS = new Set();

export default function useGoalQuestionDrafts(goal, conversationId, leftOut = NO_IDS) {
    const key = draftKey(conversationId, goal?.id);
    const openQuestions = isGoalOpen(goal) ? unansweredQuestions(goal) : [];
    const questions = openQuestions.filter((question) => !leftOut.has(question.id));
    const [saved, setSaved] = useState(() => ({ key, drafts: readDrafts(key, openQuestions) }));
    const [selected, setSelected] = useState(null);
    const drafts = saved.key === key ? saved.drafts : readDrafts(key, openQuestions);
    const current = questions.find((q) => q.id === selected) || questions[0];
    const draft = current && drafts[current.id];
    const write = (id, value) => setSaved({ key, drafts: { ...drafts, [id]: value } });
    const setAnswer = (text) => {
        if (current) write(current.id, { text, choice: '', revision: current.revision });
    };
    const nextUnanswered = (after, withDrafts) => {
        const index = questions.findIndex((q) => q.id === after);
        const rest = [...questions.slice(index + 1), ...questions.slice(0, index)];
        return rest.find((q) => !draftAnswer(withDrafts[q.id]));
    };
    const pickChoice = (choice) => {
        if (!current) return;
        const next = { ...drafts, [current.id]: { text: '', choice, revision: current.revision } };
        setSaved({ key, drafts: next });
        const following = nextUnanswered(current.id, next);
        if (following) setSelected(following.id);
    };
    const advance = () => {
        if (!current) return false;
        const following = nextUnanswered(current.id, drafts);
        if (following) setSelected(following.id);
        return Boolean(following);
    };
    const step = (offset) => {
        if (!current || questions.length < 2) return;
        const index = questions.findIndex((q) => q.id === current.id);
        setSelected(questions[(index + offset + questions.length) % questions.length].id);
    };
    useEffect(() => {
        try { localStorage.setItem(saved.key, JSON.stringify(saved.drafts)); } catch { return; }
    }, [saved]);
    const staleQuestions = questions.filter((question) => draftAnswer(drafts[question.id])
        && drafts[question.id].revision !== question.revision);
    const answers = questions.flatMap((question) => {
        const answer = drafts[question.id];
        return draftAnswer(answer) && answer.revision === question.revision
            ? [{ question_id: question.id, question_revision: question.revision, answer: draftAnswer(answer) }] : [];
    });
    const canSend = answers.length > 0 && !staleQuestions.length;
    const questionSet = `${key}:${questions.map((question) => `${question.id}:${question.revision}`).join(',')}`;
    const clearSubmitted = (sent) => setSaved((previous) => {
        const remaining = { ...(previous.key === key ? previous.drafts : drafts) };
        for (const answer of sent) {
            const item = remaining[answer.question_id];
            if (draftAnswer(item) === answer.answer && item.revision === answer.question_revision) delete remaining[answer.question_id];
        }
        return { key, drafts: remaining };
    });
    const restoreAnswers = (items) => setSaved((previous) => {
        const next = { ...(previous.key === key ? previous.drafts : drafts) };
        for (const item of items || []) {
            if (item?.type !== 'goal_question' || item.goal_id !== goal?.id) continue;
            const question = (goal?.questions || []).find((q) => q.id === item.question_id);
            if (!question || question.revision !== item.question_revision) continue;
            next[item.question_id] = question.choices?.includes(item.answer)
                ? { text: '', choice: item.answer, revision: item.question_revision }
                : { text: item.answer, choice: '', revision: item.question_revision };
        }
        return { key, drafts: next };
    });
    return {
        current, questions, questionSet, select: setSelected, text: draft?.text || '', choice: draft?.choice || '',
        setAnswer, pickChoice, advance, step, drafted: (id) => Boolean(draftAnswer(drafts[id])), answers, canSend, staleQuestions, clearSubmitted, restoreAnswers,
    };
}
