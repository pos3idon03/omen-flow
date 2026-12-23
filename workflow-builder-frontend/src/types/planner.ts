/** What the agent planner and the workflow planner have in common. */

/** A saved message. `metadata.type` is what came of a run: `error` and `stopped` are how it ended without an answer. */
export interface PlannerRow {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  message_type?: string;
  metadata?: { type?: string } | null;
}

export interface PlannerTalk {
  messages: PlannerRow[];
  /** The run that is queued or at work for it. */
  running_run_id?: string | null;
}

/** An entry of the list of conversations. */
export interface PlannerEntry {
  id: string;
  title: string;
}

export interface PlannerEvent {
  type: string;
  phase?: string;
  content?: string;
  /** A sentence, or the saved message that the run came to. */
  message?: string | PlannerRow | null;
}

/** A message on the screen. */
export interface PlannerLine {
  role: 'user' | 'assistant';
  content: string;
}
