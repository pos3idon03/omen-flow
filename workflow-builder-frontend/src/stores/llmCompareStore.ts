import { create } from 'zustand';
import { streamLLMCompare, type LLMCompareEvent } from '../api/llmCompare';
import { NO_LAST_EVENT } from '../utils/failedRequest';
import type { Attachment } from '../types/execution';

export interface ToolCallEntry {
  name: string;
  args: Record<string, unknown>;
  result?: string;
}

export interface ChatMessage {
  role: 'user' | 'assistant' | 'tool';
  content: string;
  attachments?: Attachment[];
  toolCalls?: ToolCallEntry[];
}

export interface CompareSlot {
  configId: string;
  messages: ChatMessage[];
  streaming: boolean;
  error: string | null;
}

interface LLMCompareStore {
  slots: [CompareSlot, CompareSlot, CompareSlot];
  abortControllers: (AbortController | null)[];
  systemPrompt: string;
  promptId: string;
  attachments: Attachment[];
  toolIds: string[];

  setConfig: (slot: number, configId: string) => void;
  setSystemPrompt: (prompt: string) => void;
  setPromptId: (id: string) => void;
  addAttachment: (att: Attachment) => void;
  removeAttachment: (index: number) => void;
  clearAttachments: () => void;
  toggleTool: (id: string) => void;
  clearTools: () => void;
  sendQuery: (message: string) => void;
  stopAll: () => void;
  clearAll: () => void;
}

const emptySlot = (): CompareSlot => ({
  configId: '',
  messages: [],
  streaming: false,
  error: null,
});

export const useLLMCompareStore = create<LLMCompareStore>((set, get) => ({
  slots: [emptySlot(), emptySlot(), emptySlot()],
  abortControllers: [null, null, null],
  systemPrompt: '',
  promptId: '',
  attachments: [],
  toolIds: [],

  setConfig: (slot, configId) => {
    set((state) => {
      const slots = [...state.slots] as [CompareSlot, CompareSlot, CompareSlot];
      slots[slot] = { ...slots[slot], configId, messages: [], error: null };
      return { slots };
    });
  },

  setSystemPrompt: (prompt) => {
    set({ systemPrompt: prompt });
  },

  setPromptId: (id) => {
    set({ promptId: id });
  },

  addAttachment: (att) => {
    set((state) => ({ attachments: [...state.attachments, att] }));
  },

  removeAttachment: (index) => {
    set((state) => ({
      attachments: state.attachments.filter((_, i) => i !== index),
    }));
  },

  clearAttachments: () => {
    set({ attachments: [] });
  },

  toggleTool: (id) => {
    set((state) => {
      const exists = state.toolIds.includes(id);
      return {
        toolIds: exists
          ? state.toolIds.filter((t) => t !== id)
          : [...state.toolIds, id],
      };
    });
  },

  clearTools: () => {
    set({ toolIds: [] });
  },

  sendQuery: (message) => {
    const { slots, systemPrompt, promptId, attachments, toolIds } = get();

    get().stopAll();

    const activeSlots = slots
      .map((s, i) => ({ index: i, configId: s.configId }))
      .filter((s) => s.configId);

    if (activeSlots.length === 0) return;

    const newSlots = [...slots] as [CompareSlot, CompareSlot, CompareSlot];
    const newControllers: (AbortController | null)[] = [null, null, null];
    const sentAttachments = [...attachments];

    for (const { index, configId } of activeSlots) {
      newSlots[index] = {
        ...newSlots[index],
        messages: [
          ...newSlots[index].messages,
          {
            role: 'user',
            content: message,
            attachments: sentAttachments.length > 0 ? sentAttachments : undefined,
          },
          { role: 'assistant', content: '' },
        ],
        streaming: true,
        error: null,
      };

      const slotIndex = index;
      let isOver = false;
      const controller = streamLLMCompare(
        {
          configId,
          message,
          systemPrompt: systemPrompt || null,
          promptId: promptId || null,
          attachments: sentAttachments,
          toolIds,
        },
        (event: LLMCompareEvent) => {
          isOver ||= event.type === 'done' || event.type === 'error';
          if (event.type === 'token') {
            set((state) => {
              const updated = [...state.slots] as [CompareSlot, CompareSlot, CompareSlot];
              const msgs = [...updated[slotIndex].messages];
              const last = msgs[msgs.length - 1];
              if (last?.role === 'assistant') {
                msgs[msgs.length - 1] = {
                  ...last,
                  content: last.content + event.content,
                };
              }
              updated[slotIndex] = { ...updated[slotIndex], messages: msgs };
              return { slots: updated };
            });
          } else if (event.type === 'tool_call') {
            set((state) => {
              const updated = [...state.slots] as [CompareSlot, CompareSlot, CompareSlot];
              const msgs = [...updated[slotIndex].messages];
              const last = msgs[msgs.length - 1];
              if (last?.role === 'assistant') {
                const toolCalls = [...(last.toolCalls || [])];
                toolCalls.push({ name: event.name, args: event.args });
                msgs[msgs.length - 1] = { ...last, toolCalls };
              }
              updated[slotIndex] = { ...updated[slotIndex], messages: msgs };
              return { slots: updated };
            });
          } else if (event.type === 'tool_result') {
            set((state) => {
              const updated = [...state.slots] as [CompareSlot, CompareSlot, CompareSlot];
              const msgs = [...updated[slotIndex].messages];
              const last = msgs[msgs.length - 1];
              if (last?.role === 'assistant' && last.toolCalls) {
                const toolCalls = [...last.toolCalls];
                const tc = toolCalls.find(
                  (t) => t.name === event.name && t.result === undefined,
                );
                if (tc) {
                  tc.result = event.content;
                }
                msgs[msgs.length - 1] = { ...last, toolCalls };
              }
              updated[slotIndex] = { ...updated[slotIndex], messages: msgs };
              return { slots: updated };
            });
          } else if (event.type === 'error') {
            set((state) => {
              const updated = [...state.slots] as [CompareSlot, CompareSlot, CompareSlot];
              updated[slotIndex] = {
                ...updated[slotIndex],
                streaming: false,
                error: event.message,
              };
              return { slots: updated };
            });
          }
        },
        (err) => {
          set((state) => {
            const updated = [...state.slots] as [CompareSlot, CompareSlot, CompareSlot];
            updated[slotIndex] = {
              ...updated[slotIndex],
              streaming: false,
              error: isOver ? updated[slotIndex].error : err.message,
            };
            return { slots: updated };
          });
        },
        () => {
          set((state) => {
            const updated = [...state.slots] as [CompareSlot, CompareSlot, CompareSlot];
            updated[slotIndex] = {
              ...updated[slotIndex],
              streaming: false,
              ...(isOver ? {} : { error: NO_LAST_EVENT }),
            };
            return { slots: updated };
          });
        },
      );

      newControllers[index] = controller;
    }

    set({ slots: newSlots, abortControllers: newControllers, attachments: [] });
  },

  stopAll: () => {
    const { abortControllers } = get();
    for (const c of abortControllers) {
      c?.abort();
    }
    set((state) => {
      const slots = state.slots.map((s) => ({ ...s, streaming: false })) as [
        CompareSlot,
        CompareSlot,
        CompareSlot,
      ];
      return { slots, abortControllers: [null, null, null] };
    });
  },

  clearAll: () => {
    get().stopAll();
    set({
      slots: [emptySlot(), emptySlot(), emptySlot()],
      systemPrompt: '',
      promptId: '',
      attachments: [],
      toolIds: [],
    });
  },
}));
