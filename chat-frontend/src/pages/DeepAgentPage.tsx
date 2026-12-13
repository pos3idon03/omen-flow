import { useEffect } from 'react';
import { useParams } from 'react-router-dom';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useDeepAgentStore } from '../stores/deepAgentStore';

export default function DeepAgentPage() {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const loadConversation = useDeepAgentStore((s) => s.loadConversation);

  useEffect(() => {
    if (!conversationId) return;
    // The chat itself loads a plan again that is here already but was lost.
    if (useDeepAgentStore.getState().conversationId !== conversationId) loadConversation(conversationId);
  }, [conversationId, loadConversation]);

  return (
    <div className="flex h-full overflow-hidden">
      <div className="flex-1 min-w-0 flex flex-col">
        <DeepAgentChat />
      </div>
    </div>
  );
}
