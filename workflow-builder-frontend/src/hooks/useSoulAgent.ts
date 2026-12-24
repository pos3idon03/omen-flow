import { useEffect, useRef, useState } from 'react';
import { draftSoul } from '../api/settings';
import type { PlannerLine } from '../types/planner';
import type { SoulFields, SoulKey } from '../types/settings';
import { eachSection, SOUL_SECTIONS, titlesOf } from '../utils/soulSections';
import type { PlannerChatState } from './usePlanner';

/** The limits of the server. */
const MAX_MESSAGES = 40;
const MAX_LENGTH = 4000;

/** New texts that wait for an approval. */
export interface SoulProposal {
  texts: Partial<SoulFields>;
  /** What stood in the form when they were written. */
  basis: SoulFields;
  /** The approved sections, with the text that stood in the form before. */
  saved: Partial<SoulFields>;
}

export interface SoulLine extends PlannerLine {
  proposal?: SoulProposal;
  /** Written by the page. The agent does not get it. */
  isOfPage?: boolean;
}

const FIRST = {
  empty: 'I help you to fill in the five sections. I ask a few questions, then I propose texts, and nothing is saved before you approve it.\n\n'
    + 'What does your company do, and for whom? One or two sentences are enough.',
  filled: 'I can fill in what is missing, or change what is there, for example "make the tone friendlier". '
    + 'Nothing is saved before you approve it.\n\nWhat would you like to do?',
};

export const openKeys = ({ texts, saved }: SoulProposal): SoulKey[] =>
  SOUL_SECTIONS.map(({ key }) => key).filter((key) => texts[key] !== undefined && saved[key] === undefined);

/** The one that can be approved: a newer one takes the place of those before it. */
export const latestOf = (lines: SoulLine[]) => lines.filter(({ proposal }) => proposal).pop();

/** What of the last proposal still waits. A section that the person has changed in the form since is theirs again. */
function waitingIn(lines: SoulLine[], form: SoulFields): Partial<SoulFields> {
  const proposal = latestOf(lines)?.proposal;
  if (!proposal) return {};
  return Object.fromEntries(openKeys(proposal).filter((key) => form[key] === proposal.basis[key]).map((key) => [key, proposal.texts[key]]));
}

/** The agent gets the texts themselves in `fields` and `proposed`, so here it only reads which ones it has proposed. */
function saidBy({ role, content, proposal }: SoulLine) {
  const keys = Object.keys(proposal?.texts ?? {}) as SoulKey[];
  const saved = Object.keys(proposal?.saved ?? {}) as SoulKey[];
  const approved = saved.length > 0 ? `Approved: ${titlesOf(saved)}.` : 'None is approved yet.';
  const note = keys.length > 0 ? `\n\n(I proposed new texts for: ${titlesOf(keys)}. ${approved})` : '';
  return { role, content: content.slice(0, MAX_LENGTH - note.length) + note };
}

function messagesOf(lines: SoulLine[]) {
  const newest = lines.filter(({ isOfPage }) => !isOfPage).slice(-MAX_MESSAGES);
  return newest.slice(newest.findIndex(({ role }) => role === 'user')).map(saidBy);
}

/** A chat that only this page keeps: each message is one request, which carries the whole conversation. */
export function useSoulAgent(form: SoulFields) {
  const [messages, setMessages] = useState<SoulLine[]>(() => [
    { role: 'assistant', content: Object.values(form).some((text) => text.trim()) ? FIRST.filled : FIRST.empty, isOfPage: true },
  ]);
  const [input, setInput] = useState('');
  /** The sections that the person has unticked. A new text for one of them is ticked again. */
  const [leftOut, setLeftOut] = useState(() => eachSection(() => false));
  const [running, setRunning] = useState(false);
  const [problem, setProblem] = useState('');
  const [timesSaved, setTimesSaved] = useState(0);
  /** The message that waits for an answer. */
  const request = useRef<{ line: SoulLine; own: AbortController } | null>(null);
  useEffect(() => () => request.current?.own.abort(), []);

  /** It is in the box again, to be sent as it is or otherwise. */
  const takeBack = (line: SoulLine) => {
    setMessages((now) => now.filter((one) => one !== line));
    setInput((now) => now || line.content);
  };

  const send = async () => {
    const text = input.trim();
    if (!text || running) return;
    if (text.length > MAX_LENGTH) {
      setProblem(`A message may have up to 4,000 characters. This one has ${text.length.toLocaleString('en-US')}.`);
      return;
    }
    const line: SoulLine = { role: 'user', content: text };
    const waiting = waitingIn(messages, form);
    // One that the person has unticked still stands in the list, but the agent goes by the form there.
    const proposed = Object.fromEntries(Object.entries(waiting).filter(([key]) => !leftOut[key as SoulKey]));
    const own = new AbortController();
    request.current = { line, own };
    setMessages((now) => [...now, line]);
    setInput('');
    setProblem('');
    setRunning(true);
    try {
      const answer = await draftSoul({ messages: messagesOf([...messages, line]), fields: form, proposed }, own.signal);
      if (own.signal.aborted) return;
      const isNew = (key: SoulKey) => answer.fields?.[key] !== undefined;
      setLeftOut((now) => eachSection((key) => now[key] && !isNew(key)));
      // The text of the form again: nothing is proposed for that section any more.
      const texts = Object.fromEntries(Object.entries({ ...waiting, ...answer.fields }).filter(([key, to]) => to !== form[key as SoulKey]));
      const proposal = answer.fields ? { texts, basis: form, saved: {} } : undefined;
      setMessages((now) => [...now, { role: 'assistant', content: answer.say, proposal }]);
    } catch (err) {
      if (own.signal.aborted) return;
      takeBack(line);
      setProblem((err as Error).message);
    }
    setRunning(false);
  };

  const stopRun = () => {
    if (!running || !request.current) return;
    request.current.own.abort();
    takeBack(request.current.line);
    setRunning(false);
  };

  /** These sections of the last proposal are saved. `before` is what stood in the form. */
  const noteSaved = (before: Partial<SoulFields>) => {
    setTimesSaved((now) => now + 1);
    setMessages((lines) => [
      ...lines.map((line) => (line === latestOf(lines)
        ? { ...line, proposal: { ...line.proposal!, saved: { ...line.proposal!.saved, ...before } } } : line)),
      { role: 'assistant', content: `Saved: ${titlesOf(Object.keys(before) as SoulKey[])}.`, isOfPage: true },
    ]);
  };

  const chat: PlannerChatState<SoulLine> = { messages, input, setInput, running, problem, stopRun };
  const toggle = (key: SoulKey) => setLeftOut((now) => ({ ...now, [key]: !now[key] }));
  return { chat, send, noteSaved, timesSaved, leftOut, toggle };
}
