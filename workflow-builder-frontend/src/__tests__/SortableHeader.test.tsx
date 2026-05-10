import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import SortableHeader from '../components/shared/SortableHeader';

function renderInTable(ui: React.ReactElement) {
  return render(
    <table>
      <thead>
        <tr>{ui}</tr>
      </thead>
    </table>,
  );
}

describe('SortableHeader', () => {
  it('renders the label text', () => {
    renderInTable(
      <SortableHeader
        label="Name"
        sortKey="name"
        activeSortKey="name"
        direction="asc"
        onSort={() => {}}
      />,
    );
    expect(screen.getByText('Name')).toBeInTheDocument();
  });

  it('calls onSort with the correct key on click', () => {
    const onSort = vi.fn();
    renderInTable(
      <SortableHeader
        label="Age"
        sortKey="age"
        activeSortKey="name"
        direction="asc"
        onSort={onSort}
      />,
    );

    fireEvent.click(screen.getByText('Age'));
    expect(onSort).toHaveBeenCalledWith('age');
    expect(onSort).toHaveBeenCalledTimes(1);
  });

  it('shows ascending arrow when active and direction is asc', () => {
    const { container } = renderInTable(
      <SortableHeader
        label="Name"
        sortKey="name"
        activeSortKey="name"
        direction="asc"
        onSort={() => {}}
      />,
    );

    const svg = container.querySelector('svg');
    expect(svg).toBeInTheDocument();
    expect(svg?.classList.contains('text-spotify-green')).toBe(true);
  });

  it('shows descending arrow when active and direction is desc', () => {
    const { container } = renderInTable(
      <SortableHeader
        label="Name"
        sortKey="name"
        activeSortKey="name"
        direction="desc"
        onSort={() => {}}
      />,
    );

    const svg = container.querySelector('svg');
    expect(svg).toBeInTheDocument();
    expect(svg?.classList.contains('text-spotify-green')).toBe(true);
  });

  it('does not show active arrow when column is not the active sort key', () => {
    const { container } = renderInTable(
      <SortableHeader
        label="Age"
        sortKey="age"
        activeSortKey="name"
        direction="asc"
        onSort={() => {}}
      />,
    );

    const svg = container.querySelector('svg');
    expect(svg).toBeInTheDocument();
    expect(svg?.classList.contains('text-spotify-green')).toBe(false);
    expect(svg?.classList.contains('opacity-0')).toBe(true);
  });

  it('renders as a th element', () => {
    renderInTable(
      <SortableHeader
        label="Test"
        sortKey="test"
        activeSortKey="test"
        direction="asc"
        onSort={() => {}}
      />,
    );

    const th = screen.getByText('Test').closest('th');
    expect(th).toBeInTheDocument();
    expect(th?.classList.contains('cursor-pointer')).toBe(true);
  });
});
