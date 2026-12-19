import apiClient from './client';

export interface ConversationPayload {
  title?: string;
  mode: 'manual' | 'auto';
  workflow_id?: string;
  job_position_id?: string;
  conversation_type?: 'workflow' | 'agent' | 'free_planning';
  initial_query?: string;
  agent_id?: string;
}

export interface ConversationRecord {
  id: string;
  title: string;
  mode: 'manual' | 'auto';
  workflow_id: string | null;
  thread_id: string | null;
  created_at: string;
  job_position_id: string | null;
  conversation_type: string | null;
  initial_query: string | null;
  agent_id: string | null;
  /** The run that is queued or at work for it. */
  running_run_id?: string | null;
}

export interface MessageRecord {
  id: string;
  chat_id: string;
  query: string;
  response: string;
  order_number: number;
  workflow_name: string | null;
  message_type: string;
  metadata?: Record<string, unknown> | null;
  created_at: string;
}

export interface PaginatedMessages {
  messages: MessageRecord[];
  has_more: boolean;
}

export interface UnifiedThreadRecord {
  id: string;
  job_role_name: string | null;
  conversation_type: string;
  title: string;
  query: string | null;
  created_at: string;
  kind: 'chat' | 'deep_agent';
  entity_name: string | null;
  /** The run that is queued or at work for it. None for a plan. */
  running_run_id?: string | null;
}

export interface PaginatedThreads {
  threads: UnifiedThreadRecord[];
  total: number;
  has_more: boolean;
}

export interface ThreadsFilterParams {
  limit?: number;
  offset?: number;
  conversation_type?: string;
  search?: string;
  date_from?: string;
  date_to?: string;
}

export async function listThreads(
  params: ThreadsFilterParams = {},
): Promise<PaginatedThreads> {
  const { limit = 20, offset = 0, ...filters } = params;
  const queryParams: Record<string, string | number> = { limit, offset };
  if (filters.conversation_type) queryParams.conversation_type = filters.conversation_type;
  if (filters.search) queryParams.search = filters.search;
  if (filters.date_from) queryParams.date_from = filters.date_from;
  if (filters.date_to) queryParams.date_to = filters.date_to;

  const { data } = await apiClient.get<PaginatedThreads>('/chat/threads', {
    params: queryParams,
  });
  return data;
}

export async function createConversation(
  data: ConversationPayload,
): Promise<ConversationRecord> {
  const { data: conv } = await apiClient.post<ConversationRecord>(
    '/chat/conversations',
    data,
  );
  return conv;
}

export async function listConversations(): Promise<ConversationRecord[]> {
  const { data } = await apiClient.get<ConversationRecord[]>(
    '/chat/conversations',
  );
  return data;
}

export async function updateConversation(
  chatId: string,
  data: { title?: string; thread_id?: string; workflow_id?: string; initial_query?: string; job_position_id?: string; conversation_type?: string; agent_id?: string },
): Promise<ConversationRecord> {
  const { data: conv } = await apiClient.patch<ConversationRecord>(
    `/chat/conversations/${chatId}`,
    data,
  );
  return conv;
}

export async function deleteConversation(chatId: string): Promise<void> {
  await apiClient.delete(`/chat/conversations/${chatId}`);
}

export async function fetchMessages(
  chatId: string,
  limit = 5,
  offset = 0,
): Promise<PaginatedMessages> {
  const { data } = await apiClient.get<PaginatedMessages>(
    `/chat/conversations/${chatId}/messages`,
    { params: { limit, offset } },
  );
  return data;
}

export async function updateMessage(
  chatId: string,
  messageId: string,
  data: {
    response?: string;
    workflow_name?: string;
    message_type?: string;
    metadata?: Record<string, unknown>;
  },
): Promise<MessageRecord> {
  const { data: msg } = await apiClient.patch<MessageRecord>(
    `/chat/conversations/${chatId}/messages/${messageId}`,
    data,
  );
  return msg;
}

/** Nobody can answer the question of this row any more. The server keeps the reason with it. */
export async function closeQuestion(chatId: string, messageId: string, reason: string): Promise<void> {
  await apiClient.post(`/chat/conversations/${chatId}/messages/${messageId}/close`, { reason });
}
