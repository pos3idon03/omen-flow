import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import '@testing-library/jest-dom';
import QuestionStepper from '../QuestionStepper';

const QUESTIONS = [
  { question: 'Which city?', options: ['Athens', 'Patras'] },
  { question: 'Which cuisine?', options: ['Greek', 'Italian'] },
];

describe('QuestionStepper', () => {
  it('goes question by question and sends all answers as one', async () => {
    const onSubmit = vi.fn();
    render(<QuestionStepper questions={QUESTIONS} onSubmit={onSubmit} />);
    expect(screen.getByText('Question 1 of 2')).toBeInTheDocument();
    const next = screen.getByRole('button', { name: 'Next' });
    expect(next).toBeDisabled();

    await userEvent.click(screen.getByRole('radio', { name: 'Athens' }));
    await userEvent.click(next);
    expect(screen.getByText('Question 2 of 2')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();

    await userEvent.click(screen.getByRole('radio', { name: 'Italian' }));
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }));
    expect(onSubmit).toHaveBeenCalledWith('1. Which city?\nAnswer: Athens\n\n2. Which cuisine?\nAnswer: Italian');
  });

  it('keeps earlier answers when going back', async () => {
    render(<QuestionStepper questions={QUESTIONS} onSubmit={vi.fn()} />);
    await userEvent.click(screen.getByRole('radio', { name: 'Patras' }));
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    await userEvent.click(screen.getByRole('radio', { name: 'Greek' }));
    await userEvent.click(screen.getByRole('button', { name: 'Back' }));
    expect(screen.getByRole('radio', { name: 'Patras' })).toBeChecked();
    await userEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByRole('radio', { name: 'Greek' })).toBeChecked();
  });

  it('takes a free text answer under Other, and Enter sends it', async () => {
    const onSubmit = vi.fn();
    render(<QuestionStepper questions={[QUESTIONS[0]]} onSubmit={onSubmit} />);
    expect(screen.queryByText(/Question 1 of/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Back' })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('radio', { name: 'Other' }));
    const text = screen.getByRole('textbox', { name: 'Your answer' });
    expect(text).toHaveFocus();
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();

    await userEvent.type(text, '   ');
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();
    await userEvent.type(text, 'Thessaloniki{Enter}');
    expect(onSubmit).toHaveBeenCalledWith('1. Which city?\nAnswer: Thessaloniki');
  });

  it('asks a question without options with only the text field', async () => {
    const onSubmit = vi.fn();
    render(<QuestionStepper questions={[{ question: 'Budget?', options: [] }]} onSubmit={onSubmit} />);
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
    await userEvent.type(screen.getByRole('textbox', { name: 'Your answer' }), '100 euro');
    await userEvent.click(screen.getByRole('button', { name: 'Submit' }));
    expect(onSubmit).toHaveBeenCalledWith('1. Budget?\nAnswer: 100 euro');
  });

  it('sends nothing while disabled', async () => {
    render(<QuestionStepper questions={[QUESTIONS[0]]} onSubmit={vi.fn()} disabled />);
    await userEvent.click(screen.getByRole('radio', { name: 'Athens' }));
    expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();
  });

  describe('with more than one answer allowed', () => {
    const MULTI = [{ question: 'Which cities?', options: ['Athens', 'Patras', 'Volos'], multi_select: true }];

    it('says how many to choose', () => {
      const { unmount } = render(<QuestionStepper questions={MULTI} onSubmit={vi.fn()} />);
      expect(screen.getByText('Choose one or more')).toBeInTheDocument();
      expect(screen.getByRole('group', { name: 'Which cities?' })).toBeInTheDocument();
      unmount();
      render(<QuestionStepper questions={[QUESTIONS[0]]} onSubmit={vi.fn()} />);
      expect(screen.getByText('Choose one')).toBeInTheDocument();
    });

    it('sends the ticked options in their listed order', async () => {
      const onSubmit = vi.fn();
      render(<QuestionStepper questions={MULTI} onSubmit={onSubmit} />);
      const submit = screen.getByRole('button', { name: 'Submit' });
      await userEvent.click(screen.getByRole('checkbox', { name: 'Volos' }));
      await userEvent.click(screen.getByRole('checkbox', { name: 'Patras' }));
      await userEvent.click(screen.getByRole('checkbox', { name: 'Athens' }));
      await userEvent.click(screen.getByRole('checkbox', { name: 'Patras' }));
      expect(screen.getByRole('checkbox', { name: 'Patras' })).not.toBeChecked();
      await userEvent.click(submit);
      expect(onSubmit).toHaveBeenCalledWith('1. Which cities?\nAnswer: Athens; Volos');
    });

    it('is not answered once everything is unticked', async () => {
      render(<QuestionStepper questions={MULTI} onSubmit={vi.fn()} />);
      const athens = screen.getByRole('checkbox', { name: 'Athens' });
      await userEvent.click(athens);
      expect(screen.getByRole('button', { name: 'Submit' })).toBeEnabled();
      await userEvent.click(athens);
      expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();
    });

    it('adds the Other text last, and blank Other alone is no answer', async () => {
      const onSubmit = vi.fn();
      render(<QuestionStepper questions={MULTI} onSubmit={onSubmit} />);
      await userEvent.click(screen.getByRole('checkbox', { name: 'Other' }));
      const text = screen.getByRole('textbox', { name: 'Your answer' });
      await userEvent.type(text, '  ');
      expect(screen.getByRole('button', { name: 'Submit' })).toBeDisabled();

      await userEvent.click(screen.getByRole('checkbox', { name: 'Patras' }));
      await userEvent.type(text, 'Chania');
      await userEvent.click(screen.getByRole('button', { name: 'Submit' }));
      expect(onSubmit).toHaveBeenCalledWith('1. Which cities?\nAnswer: Patras; Chania');
    });

    it('drops the Other text when Other is unticked', async () => {
      const onSubmit = vi.fn();
      render(<QuestionStepper questions={MULTI} onSubmit={onSubmit} />);
      await userEvent.click(screen.getByRole('checkbox', { name: 'Other' }));
      await userEvent.type(screen.getByRole('textbox', { name: 'Your answer' }), 'Chania');
      await userEvent.click(screen.getByRole('checkbox', { name: 'Athens' }));
      await userEvent.click(screen.getByRole('checkbox', { name: 'Other' }));
      expect(screen.queryByRole('textbox')).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole('button', { name: 'Submit' }));
      expect(onSubmit).toHaveBeenCalledWith('1. Which cities?\nAnswer: Athens');
    });
  });
});
