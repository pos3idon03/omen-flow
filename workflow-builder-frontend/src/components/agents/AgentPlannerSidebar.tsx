import { deletePlannerConversation, listPlannerConversations } from '../../api/agents';
import PlannerSidebar, { type PlannerSidebarProps } from '../planner/PlannerSidebar';

export default function AgentPlannerSidebar(props: PlannerSidebarProps) {
  return <PlannerSidebar {...props} list={listPlannerConversations} remove={deletePlannerConversation} />;
}
