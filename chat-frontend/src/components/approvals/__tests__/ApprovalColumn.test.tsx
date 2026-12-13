import React from 'react';
import { render, screen, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { vi, describe, it, expect, beforeEach, afterEach } from 'vitest';
import ApprovalColumn from '../ApprovalColumn';
import type { Approval } from '../../../types/approval';

vi.mock('../../../api/approvals', () => ({
  listApprovals: vi.fn().mockResolvedValue({ to_give: [], to_receive: [], done: [] }),
  resolveApproval: vi.fn(),
}));

vi.mock('../../../stores/approvalStore', () => ({
  useApprovalStore: (selector: (s: Record<string, unknown>) => unknown) =>
    selector({ resolveApproval: vi.fn() }),
}));

function makeApprovals(count: number): Approval[] {
  return Array.from({ length: count }, (_, i) => ({
    id: `a-${i}`,
    workflow_id: 'wf-1',
    workflow_name: 'Test Workflow',
    thread_id: `t-${i}`,
    node_name: 'agent',
    title: `Approval ${i + 1}`,
    description: `Description ${i + 1}`,
    status: 'pending' as const,
    created_at: `2026-03-10T09:0${i}:00Z`,
    requested_by_name: 'Tester',
  }));
}

const CARD_HEIGHT = 160;
const CARD_GAP = 8;

interface MockObserverInstance {
  cb: ResizeObserverCallback;
  target: Element | null;
}

let observers: MockObserverInstance[] = [];

class MockResizeObserver {
  private instance: MockObserverInstance;
  constructor(cb: ResizeObserverCallback) {
    this.instance = { cb, target: null };
    observers.push(this.instance);
  }
  observe(el: Element) {
    this.instance.target = el;
  }
  unobserve() {}
  disconnect() {
    observers = observers.filter((o) => o !== this.instance);
  }
}

function triggerResize(containerHeight: number, cardHeight: number = CARD_HEIGHT) {
  for (const obs of observers) {
    if (obs.target) {
      Object.defineProperty(obs.target, 'clientHeight', { value: containerHeight, configurable: true });
      const cards = obs.target.querySelectorAll('[data-approval-card]');
      cards.forEach((card) => {
        Object.defineProperty(card, 'offsetHeight', { value: cardHeight, configurable: true });
      });
    }
    const entry = { contentRect: { height: containerHeight } } as ResizeObserverEntry;
    obs.cb([entry], {} as ResizeObserver);
  }
}

function expectedFit(containerH: number, cardH: number = CARD_HEIGHT): number {
  return Math.max(1, Math.floor((containerH + CARD_GAP) / (cardH + CARD_GAP)));
}

describe('ApprovalColumn dynamic pagination', () => {
  const originalRO = globalThis.ResizeObserver;

  beforeEach(() => {
    observers = [];
    globalThis.ResizeObserver = MockResizeObserver as unknown as typeof ResizeObserver;
  });

  afterEach(() => {
    globalThis.ResizeObserver = originalRO;
  });

  it('defaults to showing up to 4 cards per page', () => {
    const approvals = makeApprovals(6);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    expect(screen.getByText('Approval 1')).toBeInTheDocument();
    expect(screen.getByText('Approval 4')).toBeInTheDocument();
    expect(screen.queryByText('Approval 5')).not.toBeInTheDocument();
    expect(screen.getByText('Page 1 / 2')).toBeInTheDocument();
  });

  it('reduces visible cards when container height shrinks', () => {
    const approvals = makeApprovals(6);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    act(() => {
      triggerResize(336);
    });
    expect(expectedFit(336)).toBe(2);
    expect(screen.getByText('Approval 1')).toBeInTheDocument();
    expect(screen.getByText('Approval 2')).toBeInTheDocument();
    expect(screen.queryByText('Approval 3')).not.toBeInTheDocument();
    expect(screen.getByText('Page 1 / 3')).toBeInTheDocument();
  });

  it('shows only 1 card at minimum for very small containers', () => {
    const approvals = makeApprovals(3);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    act(() => {
      triggerResize(50);
    });
    expect(expectedFit(50)).toBe(1);
    expect(screen.getByText('Approval 1')).toBeInTheDocument();
    expect(screen.queryByText('Approval 2')).not.toBeInTheDocument();
    expect(screen.getByText('Page 1 / 3')).toBeInTheDocument();
  });

  it('dynamically grows page size for large containers', () => {
    const approvals = makeApprovals(20);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    act(() => {
      triggerResize(2000);
    });
    const fit = expectedFit(2000);
    expect(screen.getByText('Approval 1')).toBeInTheDocument();
    expect(screen.getByText(`Approval ${fit}`)).toBeInTheDocument();
    expect(screen.queryByText(`Approval ${fit + 1}`)).not.toBeInTheDocument();
  });

  it('clamps current page when page size increases past current page', async () => {
    const user = userEvent.setup();
    const approvals = makeApprovals(6);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    act(() => {
      triggerResize(336);
    });
    expect(screen.getByText('Page 1 / 3')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Next' }));
    await user.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByText('Page 3 / 3')).toBeInTheDocument();

    act(() => {
      triggerResize(672);
    });
    expect(expectedFit(672)).toBe(4);
    expect(screen.getByText('Page 2 / 2')).toBeInTheDocument();
  });

  it('does not show pagination when items fit in one page', () => {
    const approvals = makeApprovals(3);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    act(() => {
      triggerResize(504);
    });
    expect(expectedFit(504)).toBe(3);

    expect(screen.queryByRole('button', { name: 'Prev' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();
  });

  it('shows pagination when items exceed dynamic page size', () => {
    const approvals = makeApprovals(3);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    act(() => {
      triggerResize(336);
    });
    expect(expectedFit(336)).toBe(2);

    expect(screen.getByRole('button', { name: 'Prev' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Next' })).toBeInTheDocument();
  });

  it('navigates pages correctly with reduced page size', async () => {
    const user = userEvent.setup();
    const approvals = makeApprovals(4);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    act(() => {
      triggerResize(336);
    });

    expect(screen.getByText('Approval 1')).toBeInTheDocument();
    expect(screen.getByText('Approval 2')).toBeInTheDocument();
    expect(screen.queryByText('Approval 3')).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByText('Approval 3')).toBeInTheDocument();
    expect(screen.getByText('Approval 4')).toBeInTheDocument();
    expect(screen.queryByText('Approval 1')).not.toBeInTheDocument();
  });

  it('adapts to actual measured card heights', () => {
    const approvals = makeApprovals(10);
    render(<ApprovalColumn title="Test" approvals={approvals} />);

    const smallCardHeight = 100;
    act(() => {
      triggerResize(440, smallCardHeight);
    });
    const fit = expectedFit(440, smallCardHeight);
    expect(fit).toBe(4);
    expect(screen.getByText(`Approval ${fit}`)).toBeInTheDocument();
    expect(screen.queryByText(`Approval ${fit + 1}`)).not.toBeInTheDocument();
  });

  it('hides the title heading when hideTitle is true', () => {
    const approvals = makeApprovals(2);
    render(<ApprovalColumn title="Hidden Title" approvals={approvals} hideTitle />);

    expect(screen.queryByText('Hidden Title')).not.toBeInTheDocument();
    expect(screen.getByText('Approval 1')).toBeInTheDocument();
  });

  it('shows the title heading by default', () => {
    const approvals = makeApprovals(2);
    render(<ApprovalColumn title="Visible Title" approvals={approvals} />);

    expect(screen.getByText('Visible Title')).toBeInTheDocument();
  });

  it('renders View buttons on cards when showActions is false', () => {
    const approvals = makeApprovals(2);
    render(<ApprovalColumn title="To Receive" approvals={approvals} showActions={false} maxPageSize={4} />);

    const viewButtons = screen.getAllByText('View');
    expect(viewButtons).toHaveLength(2);
    expect(screen.queryByText('Open')).not.toBeInTheDocument();
  });

  it('renders Open buttons on pending cards when showActions is true', () => {
    const approvals = makeApprovals(2);
    render(<ApprovalColumn title="To Give" approvals={approvals} showActions={true} maxPageSize={4} />);

    const openButtons = screen.getAllByText('Open');
    expect(openButtons).toHaveLength(2);
    expect(screen.queryByText('View')).not.toBeInTheDocument();
  });

  it('stays on its page when the list is read again, and goes back only when that page is gone', async () => {
    const { rerender } = render(<ApprovalColumn title="Done" approvals={makeApprovals(9)} maxPageSize={4} />);
    await userEvent.click(screen.getByRole('button', { name: /next/i }));
    expect(screen.getByText('Approval 5')).toBeInTheDocument();
    rerender(<ApprovalColumn title="Done" approvals={makeApprovals(9)} maxPageSize={4} />);
    expect(screen.getByText('Approval 5')).toBeInTheDocument();
    rerender(<ApprovalColumn title="Done" approvals={makeApprovals(1)} maxPageSize={4} />);
    expect(screen.getByText('Approval 1')).toBeInTheDocument();
    rerender(<ApprovalColumn title="Done" approvals={[]} maxPageSize={4} emptyText="Nothing here" />);
    expect(screen.getByText('Nothing here')).toBeInTheDocument();
  });
});
