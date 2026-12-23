import { useNavigate } from 'react-router-dom';
import { Plus } from 'lucide-react';
import { useDeepAgentStore } from '../../stores/deepAgentStore';
import { whyOtherPlanStays, whyPlanStays } from '../../utils/whyPlanStays';

/** Opens the box of the assistant on the home page. `compact`: only the icon where there is little width. */
export default function NewThreadButton({ compact = false }: { compact?: boolean }) {
  const navigate = useNavigate();

  const handleClick = () => {
    const plan = useDeepAgentStore.getState();
    // The home page leaves one that stays as it is, and shows the box all the same.
    if (!whyPlanStays(plan) && !whyOtherPlanStays(plan)) plan.clear();
    navigate('/', { state: { newThread: true } });
  };

  return (
    <button
      type="button"
      onClick={handleClick}
      className="btn btn-secondary btn-md ml-auto shrink-0"
    >
      <Plus size={16} aria-hidden />
      <span className={compact ? 'sr-only sm:not-sr-only' : ''}>New thread</span>
    </button>
  );
}
