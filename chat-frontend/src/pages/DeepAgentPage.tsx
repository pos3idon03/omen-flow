import { useEffect } from 'react';
import { useParams } from 'react-router-dom';
import DeepAgentChat from '../components/deepAgent/DeepAgentChat';
import { useDeepAgentStore } from '../stores/deepAgentStore';

export default function DeepAgentPage() {
  const { conversationId } = useParams<{ conversationId?: string }>();
  const loadConversation = useDeepAgentStore((s) => s.loadConversation);

  useEffect(() => {
    if (!conversationId) return;
    const { conversationId: storeConvId, planStatus } = useDeepAgentStore.getState();
    const alreadyActive = storeConvId === conversationId && planStatus !== 'idle';
    if (!alreadyActive) {
      loadConversation(conversationId);
    }
  }, [conversationId, loadConversation]);

  return (
    <div className="flex h-full overflow-hidden">
      <div className="flex-1 flex flex-col">
        <DeepAgentChat />
      </div>
    </div>
  );
}
