import React from 'react';
import { render, screen, fireEvent, within } from '@testing-library/react';
import '@testing-library/jest-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import Dropdown from '../Dropdown';
import type { DropdownOption } from '../Dropdown';

const OPTIONS: DropdownOption[] = [
  { value: 'a', label: 'Alpha' },
  { value: 'b', label: 'Bravo', sublabel: 'Engineering' },
  { value: 'c', label: 'Charlie' },
];

const MANY_OPTIONS: DropdownOption[] = Array.from({ length: 8 }, (_, i) => ({
  value: `opt-${i}`,
  label: `Option ${i}`,
}));

describe('Dropdown', () => {
  afterEach(() => vi.clearAllMocks());

  it('renders placeholder when no value is selected', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick one..." />,
    );
    expect(screen.getByText('Pick one...')).toBeInTheDocument();
  });

  it('renders selected option label when value is set', () => {
    render(
      <Dropdown value="b" onChange={vi.fn()} options={OPTIONS} />,
    );
    expect(screen.getByText('Bravo')).toBeInTheDocument();
  });

  it('renders the label above the trigger', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} label="My Field" />,
    );
    expect(screen.getByText('My Field')).toBeInTheDocument();
  });

  it('opens panel on click and shows options', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick one..." />,
    );
    fireEvent.click(screen.getByText('Pick one...'));
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    expect(screen.getByText('Alpha')).toBeInTheDocument();
    expect(screen.getByText('Charlie')).toBeInTheDocument();
  });

  it('calls onChange and closes panel when an option is clicked', () => {
    const onChange = vi.fn();
    render(
      <Dropdown value={null} onChange={onChange} options={OPTIONS} placeholder="Pick one..." />,
    );
    fireEvent.click(screen.getByText('Pick one...'));
    fireEvent.click(screen.getByText('Bravo'));
    expect(onChange).toHaveBeenCalledWith('b');
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('renders sublabel text for options that have one', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick..." />,
    );
    fireEvent.click(screen.getByText('Pick...'));
    expect(screen.getByText('Engineering')).toBeInTheDocument();
  });

  it('shows a check icon on the selected option', () => {
    render(
      <Dropdown value="a" onChange={vi.fn()} options={OPTIONS} />,
    );
    fireEvent.click(screen.getByText('Alpha'));
    const listbox = screen.getByRole('listbox');
    const selected = within(listbox).getByRole('option', { selected: true });
    expect(selected).toHaveTextContent('Alpha');
  });

  it('shows search input when there are more than 5 options', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={MANY_OPTIONS} placeholder="Pick..." />,
    );
    fireEvent.click(screen.getByText('Pick...'));
    expect(screen.getByPlaceholderText('Search...')).toBeInTheDocument();
  });

  it('does not show search input when there are 5 or fewer options', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick..." />,
    );
    fireEvent.click(screen.getByText('Pick...'));
    expect(screen.queryByPlaceholderText('Search...')).not.toBeInTheDocument();
  });

  it('filters options when typing in search', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={MANY_OPTIONS} placeholder="Pick..." />,
    );
    fireEvent.click(screen.getByText('Pick...'));
    const searchInput = screen.getByPlaceholderText('Search...');
    fireEvent.change(searchInput, { target: { value: 'Option 3' } });
    expect(screen.getByText('Option 3')).toBeInTheDocument();
    expect(screen.queryByText('Option 0')).not.toBeInTheDocument();
  });

  it('navigates options with ArrowDown and selects with Enter', () => {
    const onChange = vi.fn();
    render(
      <Dropdown value={null} onChange={onChange} options={OPTIONS} placeholder="Pick..." />,
    );
    const trigger = screen.getByRole('button');
    fireEvent.click(trigger);

    const listbox = screen.getByRole('listbox');
    fireEvent.keyDown(listbox, { key: 'ArrowDown' });
    fireEvent.keyDown(listbox, { key: 'Enter' });
    expect(onChange).toHaveBeenCalledWith('a');
  });

  it('navigates up with ArrowUp', () => {
    const onChange = vi.fn();
    render(
      <Dropdown value={null} onChange={onChange} options={OPTIONS} placeholder="Pick..." />,
    );
    fireEvent.click(screen.getByRole('button'));
    const listbox = screen.getByRole('listbox');
    fireEvent.keyDown(listbox, { key: 'ArrowDown' });
    fireEvent.keyDown(listbox, { key: 'ArrowDown' });
    fireEvent.keyDown(listbox, { key: 'ArrowUp' });
    fireEvent.keyDown(listbox, { key: 'Enter' });
    expect(onChange).toHaveBeenCalledWith('a');
  });

  it('closes panel on Escape', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick..." />,
    );
    fireEvent.click(screen.getByText('Pick...'));
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    fireEvent.keyDown(screen.getByRole('listbox'), { key: 'Escape' });
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('closes panel when clicking outside', () => {
    render(
      <div>
        <span data-testid="outside">outside</span>
        <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick..." />
      </div>,
    );
    fireEvent.click(screen.getByText('Pick...'));
    expect(screen.getByRole('listbox')).toBeInTheDocument();
    fireEvent.mouseDown(screen.getByTestId('outside'));
    expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
  });

  it('shows loading spinner in trigger when loading', () => {
    const { container } = render(
      <Dropdown value={null} onChange={vi.fn()} options={[]} loading placeholder="Loading..." />,
    );
    expect(container.querySelector('.animate-spin')).toBeInTheDocument();
  });

  it('shows loading spinner in panel when loading with no options', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={[]} loading placeholder="Loading..." />,
    );
    fireEvent.click(screen.getByText('Loading...'));
    const listbox = screen.getByRole('listbox');
    expect(listbox.querySelector('.animate-spin')).toBeTruthy();
  });

  it('shows empty message when no options and not loading', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={[]} emptyMessage="Nothing here" placeholder="Pick..." />,
    );
    fireEvent.click(screen.getByText('Pick...'));
    expect(screen.getByText('Nothing here')).toBeInTheDocument();
  });

  it('disables the trigger when disabled prop is true', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} disabled placeholder="Pick..." />,
    );
    expect(screen.getByRole('button')).toBeDisabled();
  });

  it('opens with ArrowDown key on trigger', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick..." />,
    );
    fireEvent.keyDown(screen.getByRole('button'), { key: 'ArrowDown' });
    expect(screen.getByRole('listbox')).toBeInTheDocument();
  });

  it('sets aria-expanded on the trigger', () => {
    render(
      <Dropdown value={null} onChange={vi.fn()} options={OPTIONS} placeholder="Pick..." />,
    );
    const btn = screen.getByRole('button');
    expect(btn).toHaveAttribute('aria-expanded', 'false');
    fireEvent.click(btn);
    expect(btn).toHaveAttribute('aria-expanded', 'true');
  });
});
