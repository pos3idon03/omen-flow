import { describe, it, expect } from 'vitest';
import { sanitizeRedirectPath } from '../utils/sanitizeRedirect';

describe('sanitizeRedirectPath', () => {
  it('returns "/" for undefined input', () => {
    expect(sanitizeRedirectPath(undefined)).toBe('/');
  });

  it('returns "/" for null input', () => {
    expect(sanitizeRedirectPath(null)).toBe('/');
  });

  it('returns "/" for empty string', () => {
    expect(sanitizeRedirectPath('')).toBe('/');
  });

  it('allows a simple relative path', () => {
    expect(sanitizeRedirectPath('/dashboard')).toBe('/dashboard');
  });

  it('allows nested relative paths', () => {
    expect(sanitizeRedirectPath('/settings/profile')).toBe('/settings/profile');
  });

  it('blocks protocol-relative URLs', () => {
    expect(sanitizeRedirectPath('//evil.com')).toBe('/');
  });

  it('blocks absolute http URLs', () => {
    expect(sanitizeRedirectPath('https://evil.com/steal')).toBe('/');
  });

  it('blocks javascript: URIs', () => {
    expect(sanitizeRedirectPath('javascript:alert(1)')).toBe('/');
  });

  it('allows root path', () => {
    expect(sanitizeRedirectPath('/')).toBe('/');
  });

  it('blocks paths not starting with /', () => {
    expect(sanitizeRedirectPath('dashboard')).toBe('/');
  });
});
