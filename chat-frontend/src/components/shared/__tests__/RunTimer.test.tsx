import React from 'react';
import { render, screen, act } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import RunTimer from '../RunTimer';
import { formatElapsed } from '../../../utils/runProgress';

describe('formatElapsed', () => {
  it('formats zero seconds', () => {
    expect(formatElapsed(0)).toBe('0:00');
  });

  it('formats seconds under a minute', () => {
    expect(formatElapsed(5000)).toBe('0:05');
    expect(formatElapsed(45000)).toBe('0:45');
  });

  it('formats minutes and seconds', () => {
    expect(formatElapsed(65000)).toBe('1:05');
    expect(formatElapsed(600000)).toBe('10:00');
  });

  it('floors partial seconds', () => {
    expect(formatElapsed(1500)).toBe('0:01');
  });
});

describe('RunTimer', () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders the elapsed time', () => {
    const startedAt = Date.now() - 5000;
    render(<RunTimer startedAt={startedAt} />);
    expect(screen.getByText('0:05')).toBeInTheDocument();
  });

  it('updates every second', () => {
    const startedAt = Date.now() - 3000;
    render(<RunTimer startedAt={startedAt} />);
    expect(screen.getByText('0:03')).toBeInTheDocument();

    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByText('0:05')).toBeInTheDocument();
  });
});
