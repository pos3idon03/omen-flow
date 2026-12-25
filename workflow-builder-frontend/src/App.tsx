import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';
import AuthGuard from './components/auth/AuthGuard';
import AppLayout from './components/layout/AppLayout';
import SignInPage from './pages/SignInPage';
import SignUpPage from './pages/SignUpPage';
import ForgotPasswordPage from './pages/ForgotPasswordPage';
import ResetPasswordPage from './pages/ResetPasswordPage';
import DashboardPage from './pages/DashboardPage';
import WorkflowEditorPage from './pages/WorkflowEditorPage';
import LLMConfigsPage from './pages/LLMConfigsPage';
import LLMVendorsPage from './pages/LLMVendorsPage';
import ToolsPage from './pages/ToolsPage';
import ConnectedAppsPage from './pages/ConnectedAppsPage';
import PromptsPage from './pages/PromptsPage';
import SkillsPage from './pages/SkillsPage';
import ObservabilityPage from './pages/ObservabilityPage';
import RAGPage from './pages/RAGPage';
import RAGDetailPage from './pages/RAGDetailPage';
import OfficePage from './pages/OfficePage';
import RolesPage from './pages/RolesPage';
import SettingsPage from './pages/SettingsPage';
import DocumentationPage from './pages/DocumentationPage';
import ToolInstructionsPage from './pages/ToolInstructionsPage';
import WorkflowRunDetailPage from './pages/WorkflowRunDetailPage';
import WorkflowPlannerPage from './pages/WorkflowPlannerPage';
import WorkflowNodeEditorPage from './pages/WorkflowNodeEditorPage';
import ApprovalsPage from './pages/ApprovalsPage';
import AgentsPage from './pages/AgentsPage';
import AgentEditorPage from './pages/AgentEditorPage';
import AgentPlannerPage from './pages/AgentPlannerPage';
import SimulatorPage from './pages/SimulatorPage';
import JobPositionsPage from './pages/JobPositionsPage';
import JobPositionEditorPage from './pages/JobPositionEditorPage';
import LLMComparePage from './pages/LLMComparePage';
import AgentDetailPage from './pages/AgentDetailPage';
import OAuthCallbackPage from './pages/OAuthCallbackPage';

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/signin" element={<SignInPage />} />
        <Route path="/signup" element={<SignUpPage />} />
        <Route path="/forgot-password" element={<ForgotPasswordPage />} />
        <Route path="/reset-password" element={<ResetPasswordPage />} />
        <Route element={<AuthGuard />}>
          <Route element={<AppLayout />}>
            <Route path="/" element={<Navigate to="/observability" replace />} />
            <Route path="/workflows" element={<DashboardPage />} />
            <Route path="/job-positions" element={<JobPositionsPage />} />
            <Route path="/job-positions/:id" element={<JobPositionEditorPage />} />
            <Route path="/simulator" element={<SimulatorPage />} />
            <Route path="/agents" element={<AgentsPage />} />
            <Route path="/agents/planner" element={<AgentPlannerPage />} />
            <Route path="/agents/:id" element={<AgentEditorPage />} />
            <Route path="/workflows/planner" element={<WorkflowPlannerPage />} />
            <Route path="/workflows/:id" element={<WorkflowEditorPage />} />
            <Route path="/workflows/:workflowId/nodes/:nodeId" element={<WorkflowNodeEditorPage />} />
            <Route path="/llm-compare" element={<LLMComparePage />} />
            <Route path="/llm-configs" element={<LLMConfigsPage />} />
            <Route path="/llm-vendors" element={<LLMVendorsPage />} />
            <Route path="/tools" element={<ToolsPage />} />
            <Route path="/connected-apps" element={<ConnectedAppsPage />} />
            <Route path="/tools/:id/instructions" element={<ToolInstructionsPage />} />
            <Route path="/oauth/callback" element={<OAuthCallbackPage />} />
            <Route path="/approvals" element={<ApprovalsPage />} />
            <Route path="/prompts" element={<PromptsPage />} />
            <Route path="/skills" element={<SkillsPage />} />
            <Route path="/observability" element={<ObservabilityPage />} />
            <Route path="/observability/workflows/:workflowId" element={<WorkflowRunDetailPage />} />
            <Route path="/observability/agents/:agentName" element={<AgentDetailPage />} />
            <Route path="/rag" element={<RAGPage />} />
            <Route path="/rag/:id" element={<RAGDetailPage />} />
            <Route path="/office" element={<OfficePage />} />
            <Route path="/roles" element={<RolesPage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="/documentation" element={<DocumentationPage />} />
          </Route>
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
