import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import BrandIcon from '../components/shared/BrandIcon';

describe('BrandIcon', () => {
  it('renders an icon for a known tool name', () => {
    const { container } = render(<BrandIcon name="google_search" />);
    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
  });

  it('renders an icon for a known vendor name', () => {
    const { container } = render(<BrandIcon vendor="openai" />);
    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
  });

  it('returns null for an unknown tool name', () => {
    const { container } = render(<BrandIcon name="unknown_toolkit" />);
    expect(container.innerHTML).toBe('');
  });

  it('returns null when no props are provided', () => {
    const { container } = render(<BrandIcon />);
    expect(container.innerHTML).toBe('');
  });

  it('applies custom size and className', () => {
    const { container } = render(
      <BrandIcon name="excel_toolkit" size={24} className="text-red-500" />,
    );
    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
    expect(svg!.getAttribute('class')).toContain('text-red-500');
  });

  it('prefers tool name lookup over vendor', () => {
    const { container } = render(
      <BrandIcon name="pdf_toolkit" vendor="openai" />,
    );
    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
  });

  it('falls back to vendor when tool name has no match', () => {
    const { container } = render(
      <BrandIcon name="unknown_tool" vendor="anthropic" />,
    );
    const svg = container.querySelector('svg');
    expect(svg).toBeTruthy();
  });

  it('renders icons for the tools that have a brand', () => {
    const tools = [
      'google_search',
      'google_maps',
      'excel_toolkit',
      'word_toolkit',
      'powerpoint_toolkit',
      'pdf_toolkit',
      'code_execution',
    ];
    tools.forEach((tool) => {
      const { container, unmount } = render(<BrandIcon name={tool} />);
      expect(container.querySelector('svg')).toBeTruthy();
      unmount();
    });
  });

  it('renders icons for LLM vendors', () => {
    const vendors = ['openai', 'anthropic', 'google', 'vertex_ai', 'ollama'];
    vendors.forEach((vendor) => {
      const { container, unmount } = render(<BrandIcon vendor={vendor} />);
      expect(container.querySelector('svg')).toBeTruthy();
      unmount();
    });
  });
});
