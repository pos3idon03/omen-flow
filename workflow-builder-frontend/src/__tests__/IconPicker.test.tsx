import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import IconPicker, { getJobIcon, JOB_ICONS, ICON_COLORS } from '../components/shared/IconPicker';
import { Briefcase, Code } from 'lucide-react';

describe('IconPicker', () => {
  it('renders with the selected icon label', () => {
    render(<IconPicker value="Code" color="bg-blue-500" onChange={() => {}} />);
    expect(screen.getByText('Developer')).toBeInTheDocument();
  });

  it('renders label when provided', () => {
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={() => {}} label="Icon" />);
    expect(screen.getByText('Icon')).toBeInTheDocument();
  });

  it('shows avatar circle with selected color', () => {
    const { container } = render(
      <IconPicker value="Briefcase" color="bg-blue-500" onChange={() => {}} />,
    );
    const avatar = container.querySelector('.rounded-full.bg-blue-500');
    expect(avatar).toBeInTheDocument();
  });

  it('opens dropdown on click', async () => {
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={() => {}} />);

    await user.click(screen.getByText('Briefcase'));
    expect(screen.getByPlaceholderText('Search icons...')).toBeInTheDocument();
  });

  it('shows color palette in dropdown', async () => {
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={() => {}} />);

    await user.click(screen.getByText('Briefcase'));
    expect(screen.getByText('Color')).toBeInTheDocument();
    expect(screen.getByTitle('Blue')).toBeInTheDocument();
    expect(screen.getByTitle('Emerald')).toBeInTheDocument();
  });

  it('calls onChange with new color when a color swatch is clicked', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={onChange} />);

    await user.click(screen.getByText('Briefcase'));
    await user.click(screen.getByTitle('Blue'));

    expect(onChange).toHaveBeenCalledWith('Briefcase', 'bg-blue-500');
  });

  it('filters icons by search term', async () => {
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={() => {}} />);

    await user.click(screen.getByText('Briefcase'));
    const searchInput = screen.getByPlaceholderText('Search icons...');
    await user.type(searchInput, 'Developer');

    expect(screen.getByTitle('Developer')).toBeInTheDocument();
    expect(screen.queryByTitle('Accounting')).not.toBeInTheDocument();
  });

  it('calls onChange with icon name when an icon is selected', async () => {
    const onChange = vi.fn();
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-blue-500" onChange={onChange} />);

    await user.click(screen.getByText('Briefcase'));
    await user.click(screen.getByTitle('Developer'));

    expect(onChange).toHaveBeenCalledWith('Code', 'bg-blue-500');
  });

  it('closes dropdown after icon selection', async () => {
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={() => {}} />);

    await user.click(screen.getByText('Briefcase'));
    expect(screen.getByPlaceholderText('Search icons...')).toBeInTheDocument();

    await user.click(screen.getByTitle('Developer'));
    expect(screen.queryByPlaceholderText('Search icons...')).not.toBeInTheDocument();
  });

  it('shows "No icons match" for empty search results', async () => {
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={() => {}} />);

    await user.click(screen.getByText('Briefcase'));
    const searchInput = screen.getByPlaceholderText('Search icons...');
    await user.type(searchInput, 'xyznonexistent');

    expect(screen.getByText('No icons match your search')).toBeInTheDocument();
  });

  it('groups icons by category', async () => {
    const user = userEvent.setup();
    render(<IconPicker value="Briefcase" color="bg-slate-500" onChange={() => {}} />);

    await user.click(screen.getByText('Briefcase'));

    expect(screen.getByText('General')).toBeInTheDocument();
    expect(screen.getByText('Technology')).toBeInTheDocument();
    expect(screen.getByText('Business')).toBeInTheDocument();
  });

  it('renders icon previews with the selected color in the grid', async () => {
    const user = userEvent.setup();
    const { container } = render(
      <IconPicker value="Briefcase" color="bg-red-500" onChange={() => {}} />,
    );

    await user.click(screen.getByText('Briefcase'));
    const avatarCircles = container.querySelectorAll('.rounded-full.bg-red-500');
    expect(avatarCircles.length).toBeGreaterThan(1);
  });
});

describe('getJobIcon', () => {
  it('returns the correct icon component for a known name', () => {
    expect(getJobIcon('Code')).toBe(Code);
  });

  it('returns Briefcase as fallback for unknown names', () => {
    expect(getJobIcon('UnknownIcon')).toBe(Briefcase);
  });

  it('returns Briefcase for empty string', () => {
    expect(getJobIcon('')).toBe(Briefcase);
  });
});

describe('JOB_ICONS', () => {
  it('has unique icon names', () => {
    const names = JOB_ICONS.map((e) => e.name);
    expect(new Set(names).size).toBe(names.length);
  });

  it('includes Briefcase as default', () => {
    expect(JOB_ICONS.find((e) => e.name === 'Briefcase')).toBeDefined();
  });

  it('every entry has required fields', () => {
    for (const entry of JOB_ICONS) {
      expect(entry.name).toBeTruthy();
      expect(entry.component).toBeTruthy();
      expect(entry.label).toBeTruthy();
      expect(entry.category).toBeTruthy();
    }
  });
});

describe('ICON_COLORS', () => {
  it('has unique color names', () => {
    const names = ICON_COLORS.map((c) => c.name);
    expect(new Set(names).size).toBe(names.length);
  });

  it('includes the default slate color', () => {
    expect(ICON_COLORS.find((c) => c.name === 'bg-slate-500')).toBeDefined();
  });

  it('provides at least 10 color options', () => {
    expect(ICON_COLORS.length).toBeGreaterThanOrEqual(10);
  });
});
