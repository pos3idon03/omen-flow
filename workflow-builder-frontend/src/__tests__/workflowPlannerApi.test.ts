import { beforeEach, expect, it, vi } from 'vitest';
import apiClient from '../api/client';
import { copyWithChanges, fingerprintOf, listWorkflowPlannerConversations, startWorkflowPlanner } from '../api/workflowPlanner';

beforeEach(() => {
  vi.spyOn(apiClient, 'get').mockResolvedValue({ data: { conversations: [], fingerprint: 'now' } });
  vi.spyOn(apiClient, 'post').mockResolvedValue({ data: {} });
});

it('asks for the conversations of one workflow, and else for those about new ones', async () => {
  await listWorkflowPlannerConversations('wf');
  expect(apiClient.get).toHaveBeenLastCalledWith('/workflow-planner/conversations', { params: { workflow_id: 'wf' } });
  await listWorkflowPlannerConversations();
  expect(apiClient.get).toHaveBeenLastCalledWith('/workflow-planner/conversations', { params: { workflow_id: undefined } });
});

it('says which workflow a message is about', async () => {
  await startWorkflowPlanner('Shorter', null, 'r-1', 'wf');
  expect(apiClient.post).toHaveBeenLastCalledWith('/workflow-planner/start', {
    intent: 'Shorter', conversation_id: null, request_id: 'r-1', workflow_id: 'wf',
  });
});

it('reads how a workflow is saved now', async () => {
  expect(await fingerprintOf('wf')).toBe('now');
  expect(apiClient.get).toHaveBeenLastCalledWith('/workflow-planner/fingerprint/wf');
});

it('asks for a copy with the changes of a message', async () => {
  await copyWithChanges('talk', 'm-1', 'New name');
  expect(apiClient.post).toHaveBeenLastCalledWith('/workflow-planner/conversations/talk/messages/m-1/copy', { name: 'New name' });
});
