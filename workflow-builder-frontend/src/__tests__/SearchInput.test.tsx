import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import SearchInput from '../components/shared/SearchInput';

describe('SearchInput', () => {
  it('renders with the given placeholder', () => {
    render(<SearchInput value="" onChange={() => {}} placeholder="Search items..." />);
    expect(screen.getByPlaceholderText('Search items...')).toBeInTheDocument();
  });

  it('renders with default placeholder when none is provided', () => {
    render(<SearchInput value="" onChange={() => {}} />);
    expect(screen.getByPlaceholderText('Search...')).toBeInTheDocument();
  });

  it('calls onChange when the user types', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<SearchInput value="" onChange={onChange} />);

    await user.type(screen.getByPlaceholderText('Search...'), 'hello');

    expect(onChange).toHaveBeenCalledTimes(5);
    expect(onChange).toHaveBeenLastCalledWith('o');
  });

  it('shows the clear button when value is non-empty', () => {
    render(<SearchInput value="test" onChange={() => {}} />);
    expect(screen.getByRole('button')).toBeInTheDocument();
  });

  it('does not show the clear button when value is empty', () => {
    render(<SearchInput value="" onChange={() => {}} />);
    expect(screen.queryByRole('button')).not.toBeInTheDocument();
  });

  it('calls onChange with empty string when clear button is clicked', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<SearchInput value="test" onChange={onChange} />);

    await user.click(screen.getByRole('button'));
    expect(onChange).toHaveBeenCalledWith('');
  });
});
