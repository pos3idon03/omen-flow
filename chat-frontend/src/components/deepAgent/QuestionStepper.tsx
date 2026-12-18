import { useEffect, useId, useRef, useState } from 'react';
import type { ClarifyingQuestion } from '../../api/deepAgent';
import Button from '../shared/Button';

const OTHER = '\u0000other';

interface Answer {
  /** An option, OTHER, or none yet. */
  choice: string;
  other: string;
}

interface QuestionStepperProps {
  questions: ClarifyingQuestion[];
  /** All answers as one reply. */
  onSubmit: (answer: string) => void;
  disabled?: boolean;
}

const answerOf = ({ choice, other }: Answer) => (choice === OTHER ? other.trim() : choice);

/** Asks the questions of a clarification one at a time, then sends all answers at once. */
export default function QuestionStepper({ questions, onSubmit, disabled = false }: QuestionStepperProps) {
  const id = useId();
  const [index, setIndex] = useState(0);
  const [answers, setAnswers] = useState<Answer[]>(() =>
    // Without options the free answer is the only one.
    questions.map((q) => ({ choice: q.options.length ? '' : OTHER, other: '' })),
  );
  const headingRef = useRef<HTMLSpanElement>(null);
  const moved = useRef(false);

  // After Next or Back, a screen reader hears the new question.
  useEffect(() => {
    if (moved.current) headingRef.current?.focus();
  }, [index]);

  const { question, options } = questions[index];
  const answer = answers[index];
  const isLast = index === questions.length - 1;
  const canGo = !disabled && !!answerOf(answer);

  const change = (patch: Partial<Answer>) =>
    setAnswers((all) => all.map((a, i) => (i === index ? { ...answer, ...patch } : a)));

  const go = () => {
    if (!canGo) return;
    if (!isLast) {
      moved.current = true;
      setIndex(index + 1);
      return;
    }
    onSubmit(questions.map((q, i) => `${i + 1}. ${q.question}\nAnswer: ${answerOf(answers[i])}`).join('\n\n'));
  };

  const choices = options.length ? [...options, OTHER] : [];
  return (
    <form
      className="mt-1"
      onSubmit={(e) => {
        e.preventDefault();
        go();
      }}
    >
      <fieldset key={index} disabled={disabled} className="min-w-0">
        <legend className="mb-3">
          <span id={`${id}-q`} ref={headingRef} tabIndex={-1} className="block rounded focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green">
            {questions.length > 1 && (
              <span className="block text-[11px] font-medium text-amber-400">
                Question {index + 1} of {questions.length}
              </span>
            )}
            <span className="block text-sm text-spotify-white break-words">{question}</span>
          </span>
        </legend>

        <div role={choices.length ? 'radiogroup' : undefined} aria-labelledby={`${id}-q`} className="space-y-2">
          {choices.map((option, i) => (
            <label
              // toQuestions offers each option once; the index only guards other callers.
              key={`${i}-${option}`}
              className="flex min-h-[44px] md:min-h-[36px] cursor-pointer items-center gap-3 rounded-lg border border-spotify-gray px-3 py-2
                text-sm text-spotify-white transition-colors hover:border-spotify-silver
                has-[:checked]:border-spotify-green has-[:checked]:bg-spotify-green/10
                has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-spotify-green"
            >
              <input
                type="radio"
                name={`${id}-${index}`}
                value={option}
                checked={answer.choice === option}
                onChange={() => change({ choice: option })}
                className="h-4 w-4 shrink-0 accent-spotify-green focus:outline-none"
              />
              <span className="min-w-0 break-words">{option === OTHER ? 'Other' : option}</span>
            </label>
          ))}

          {answer.choice === OTHER && (
            <textarea
              aria-label="Your answer"
              autoFocus={options.length > 0}
              rows={2}
              value={answer.other}
              onChange={(e) => change({ other: e.target.value })}
              onKeyDown={(e) => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault();
                  go();
                }
              }}
              placeholder="Type your answer"
              className="spotify-input min-h-[44px] w-full resize-y text-sm"
            />
          )}
        </div>
      </fieldset>

      <div className="mt-4 flex flex-wrap items-center justify-end gap-2">
        {index > 0 && (
          <Button
            type="button"
            size="sm"
            variant="ghost"
            disabled={disabled}
            onClick={() => {
              moved.current = true;
              setIndex(index - 1);
            }}
            className="focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
          >
            Back
          </Button>
        )}
        <Button
          type="submit"
          size="sm"
          disabled={!canGo}
          className="focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green"
        >
          {isLast ? 'Submit' : 'Next'}
        </Button>
      </div>
    </form>
  );
}
