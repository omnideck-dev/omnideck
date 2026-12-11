import { useMemo, useState } from 'react';

import useGoalQuestionDrafts from './useGoalQuestionDrafts.js';
import { formatRunTime, isGoalOpen } from './goalStatus.js';

function goalAnswers(message) {
    return (message.context || []).filter((item) => item?.type === 'goal_question');
}

export default function useGoalComposer({ goal, conversationId, queue, onSendAnswers }) {
    const [inFlight, setInFlight] = useState([]);
    const queuedIds = useMemo(() => queue.flatMap((message) => goalAnswers(message)
        .filter((item) => item.goal_id === goal?.id).map((item) => item.question_id)), [queue, goal?.id]);
    const leftOut = useMemo(() => new Set([...queuedIds, ...inFlight.map((answer) => answer.question_id)]),
        [queuedIds, inFlight]);
    const questions = useGoalQuestionDrafts(goal, conversationId, leftOut);

    const submit = () => {
        if (!questions.canSend) return;
        const answers = questions.answers;
        setInFlight((current) => [...current, ...answers]);
        Promise.resolve(onSendAnswers(goal.id, answers.map((answer) => ({
            question_id: answer.question_id, question_revision: answer.question_revision,
            question: questions.questions.find((question) => question.id === answer.question_id).question,
            answer: answer.answer,
        })))).then((result) => {
            if (!result?.queued) questions.clearSubmitted(answers);
            setInFlight((current) => current.filter((answer) => !answers.includes(answer)));
        }, () => {
            setInFlight((current) => current.filter((answer) => !answers.includes(answer)));
        });
    };

    const takeReturned = (messages) => {
        const texts = [];
        for (const message of messages) {
            if (goalAnswers(message).length) questions.restoreAnswers(message.context);
            else if (message.content) texts.push(message.content);
        }
        return texts;
    };

    const rows = useMemo(() => queueRows(queue), [queue]);
    return {
        goalOpen: isGoalOpen(goal),
        stopTitle: stopTitle(goal),
        queueRows: rows,
        questions,
        submit,
        takeReturned,
    };
}

function queueRows(queue) {
    return queue.map((message) => {
        const answers = goalAnswers(message).length;
        return answers
            ? { id: message.id, label: `Answers to ${answers} ${answers === 1 ? 'question' : 'questions'}`, editable: false }
            : { id: message.id, label: message.content, editable: true };
    });
}

function stopTitle(goal) {
    if (!isGoalOpen(goal)) return 'Stop generation';
    const next = goal.next;
    if (next?.kind === 'wake' && Date.parse(next.at) > Date.now()) {
        return `Stops this run. The goal will still run ${formatRunTime(next.at)}.`;
    }
    return 'Stops this run. The goal will wait for you.';
}
