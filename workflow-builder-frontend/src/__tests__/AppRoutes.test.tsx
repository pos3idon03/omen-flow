import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { Outlet } from 'react-router-dom';
import App from '../App';

vi.mock('../components/auth/AuthGuard', () => ({
  default: () => <Outlet />,
}));

vi.mock('../components/layout/AppLayout', () => ({
  default: () => (
    <div>
      <div>App Layout</div>
      <Outlet />
    </div>
  ),
}));

vi.mock('../pages/DashboardPage', () => ({
  default: () => <div>Dashboard Page</div>,
}));

vi.mock('../pages/WorkflowEditorPage', () => ({
  default: () => <div>Workflow Editor Page</div>,
}));

vi.mock('../pages/LLMConfigsPage', () => ({
  default: () => <div>LLM Configs Page</div>,
}));

vi.mock('../pages/LLMVendorsPage', () => ({
  default: () => <div>LLM Vendors Page</div>,
}));

vi.mock('../pages/ToolsPage', () => ({
  default: () => <div>Tools Page</div>,
}));

vi.mock('../pages/PromptsPage', () => ({
  default: () => <div>Prompts Page</div>,
}));

vi.mock('../pages/ObservabilityPage', () => ({
  default: () => <div>Observability Page</div>,
}));

vi.mock('../pages/WorkflowRunDetailPage', () => ({
  default: () => <div>Workflow Run Detail Page</div>,
}));

vi.mock('../pages/RAGPage', () => ({
  default: () => <div>RAG Page</div>,
}));

vi.mock('../pages/RAGDetailPage', () => ({
  default: () => <div>RAG Detail Page</div>,
}));

vi.mock('../pages/OfficePage', () => ({
  default: () => <div>Office Page</div>,
}));

vi.mock('../pages/SettingsPage', () => ({
  default: () => <div>Settings Page</div>,
}));

vi.mock('../pages/DocumentationPage', () => ({
  default: () => <div>Documentation Page</div>,
}));

vi.mock('../pages/ToolInstructionsPage', () => ({
  default: () => <div>Tool Instructions Page</div>,
}));

vi.mock('../pages/WorkflowNodeEditorPage', () => ({
  default: () => <div>Workflow Node Editor Page</div>,
}));

vi.mock('../pages/AgentsPage', () => ({
  default: () => <div>Agents Page</div>,
}));

vi.mock('../pages/AgentEditorPage', () => ({
  default: () => <div>Agent Editor Page</div>,
}));

vi.mock('../pages/AgentPlannerPage', () => ({
  default: () => <div>Agent Planner Page</div>,
}));

vi.mock('../pages/WorkflowPlannerPage', () => ({
  default: () => <div>Workflow Planner Page</div>,
}));

vi.mock('../pages/SimulatorPage', () => ({
  default: () => <div>Simulator Page</div>,
}));

vi.mock('../pages/JobPositionsPage', () => ({
  default: () => <div>Job Positions Page</div>,
}));

vi.mock('../pages/JobPositionEditorPage', () => ({
  default: () => <div>Job Position Editor Page</div>,
}));

vi.mock('../pages/LLMComparePage', () => ({
  default: () => <div>LLM Compare Page</div>,
}));

vi.mock('../pages/RolesPage', () => ({
  default: () => <div>Roles Page</div>,
}));

vi.mock('../pages/SignInPage', () => ({
  default: () => <div>Sign In Page</div>,
}));

vi.mock('../pages/SignUpPage', () => ({
  default: () => <div>Sign Up Page</div>,
}));

vi.mock('../pages/ForgotPasswordPage', () => ({
  default: () => <div>Forgot Password Page</div>,
}));

vi.mock('../pages/ResetPasswordPage', () => ({
  default: () => <div>Reset Password Page</div>,
}));

describe('App routes', () => {
  it('redirects / to /observability', async () => {
    window.history.pushState({}, '', '/');
    render(<App />);
    expect(await screen.findByText('Observability Page')).toBeInTheDocument();
  });

  it('renders the observability route', async () => {
    window.history.pushState({}, '', '/observability');
    render(<App />);
    expect(await screen.findByText('Observability Page')).toBeInTheDocument();
  });

  it('renders the workflows route', async () => {
    window.history.pushState({}, '', '/workflows');
    render(<App />);
    expect(await screen.findByText('Dashboard Page')).toBeInTheDocument();
  });

  it('takes the planner for a page, not for a workflow with this id', async () => {
    window.history.pushState({}, '', '/workflows/planner');
    render(<App />);
    expect(await screen.findByText('Workflow Planner Page')).toBeInTheDocument();
  });

  it('renders the workflow detail route', async () => {
    window.history.pushState({}, '', '/observability/workflows/wf-123');
    render(<App />);
    expect(await screen.findByText('Workflow Run Detail Page')).toBeInTheDocument();
  });
});
