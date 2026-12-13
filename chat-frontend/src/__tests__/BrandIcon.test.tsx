import { describe, it, expect } from 'vitest';
import { render } from '@testing-library/react';
import BrandIcon from '../components/shared/BrandIcon';

describe('BrandIcon', () => {
  it.each(['telegram', 'slack'])('renders the icon of %s', (name) => {
    const { container } = render(<BrandIcon name={name} size={24} className="text-red-500" />);
    expect(container.querySelector('svg')!.getAttribute('class')).toContain('text-red-500');
  });

  it('returns null for an unknown name and without a name', () => {
    const { container } = render(<><BrandIcon name="unknown" /><BrandIcon /></>);
    expect(container.innerHTML).toBe('');
  });
});
