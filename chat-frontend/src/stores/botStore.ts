import { create } from 'zustand';
import { getTriggerStatus, type BotService, type UserTriggerStatusItem } from '../api/userTriggers';
import { onSignOut, sameSession } from './session';

/** A personal bot answers nobody until its owner has sent it a one-time code. */
export const waitsForOwner = (bot: UserTriggerStatusItem) => bot.connected && bot.is_active && bot.needs_pairing;

interface BotStore {
  /** Which bots wait for their owner. Only that: the codes are secrets and stay on the card. */
  waiting: BotService[];
  show: (bots: UserTriggerStatusItem[]) => void;
  fetch: () => Promise<void>;
  reset: () => void;
}

export const useBotStore = create<BotStore>((set, get) => ({
  waiting: [],
  show: (bots) => set({ waiting: bots.filter(waitsForOwner).map((bot) => bot.service as BotService) }),
  fetch: async () => {
    const isMine = sameSession();
    try {
      const { triggers } = await getTriggerStatus();
      if (isMine()) get().show(triggers);
    } catch {
      // Only a hint. The settings say why the bots cannot be shown.
    }
  },
  reset: () => set({ waiting: [] }),
}));

onSignOut(() => useBotStore.getState().reset());
