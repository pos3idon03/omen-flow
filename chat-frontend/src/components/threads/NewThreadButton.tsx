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
      className="ml-auto flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-medium
        text-spotify-green bg-spotify-lavender hover:bg-spotify-green hover:text-white transition-colors shrink-0
        focus:outline-none focus-visible:ring-2 focus-visible:ring-spotify-green focus-visible:ring-offset-2"
    >
      <Plus size={16} aria-hidden />
      <span className={compact ? 'sr-only sm:not-sr-only' : ''}>New thread</span>
    </button>
  );
}
