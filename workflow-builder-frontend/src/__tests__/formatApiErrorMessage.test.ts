import { describe, it, expect } from 'vitest';
import { formatApiErrorMessage } from '../utils/formatApiErrorMessage';

describe('formatApiErrorMessage', () => {
  it('returns null for non-object', () => {
    expect(formatApiErrorMessage(null)).toBeNull();
    expect(formatApiErrorMessage(undefined)).toBeNull();
    expect(formatApiErrorMessage('x')).toBeNull();
  });

  it('formats FastAPI validation array', () => {
    const data = {
      detail: [
        { loc: ['body', 'name'], msg: 'field required', type: 'value_error.missing' },
        { loc: ['body', 'config'], msg: 'invalid type', type: 'type_error' },
      ],
    };
    const s = formatApiErrorMessage(data);
    expect(s).toContain('name: field required');
    expect(s).toContain('config: invalid type');
    expect(s).toContain(';');
  });

  it('uses string detail', () => {
    expect(formatApiErrorMessage({ detail: 'Not found' })).toBe('Not found');
  });

  it('uses top-level message string', () => {
    expect(formatApiErrorMessage({ message: 'Server error' })).toBe('Server error');
  });

  it('stringifies object message when no detail', () => {
    expect(formatApiErrorMessage({ message: { code: 1 } } as unknown as Record<string, unknown>)).toBe(
      '{"code":1}'
    );
  });
});
