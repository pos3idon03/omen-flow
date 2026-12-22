import { describe, expect, it } from 'vitest';
import { isSignedAddress } from '../../api/storedFile';
import { isDocumentUrl, suggestedDownloadFilename } from '../markdownLinks';

describe('markdownLinks', () => {
  describe('isDocumentUrl', () => {
    it('returns true for https URLs with document extension in path', () => {
      expect(isDocumentUrl('https://storage.example.com/bucket/report.pdf')).toBe(true);
      expect(isDocumentUrl('https://x.supabase.co/storage/v1/object/sign/a/b.docx?token=abc')).toBe(true);
    });

    it('returns false for image URLs', () => {
      expect(isDocumentUrl('https://cdn.example.com/img/photo.jpg')).toBe(false);
      expect(isDocumentUrl('https://cdn.example.com/img/photo.png?x=1')).toBe(false);
    });

    it('returns false for web pages and empty input', () => {
      expect(isDocumentUrl('https://example.com/page')).toBe(false);
      expect(isDocumentUrl(undefined)).toBe(false);
      expect(isDocumentUrl('')).toBe(false);
    });
  });

  describe('isSignedAddress', () => {
    it('returns true for Supabase signed storage URLs', () => {
      expect(
        isSignedAddress(
          'https://abc.supabase.co/storage/v1/object/sign/attachments/pdf/file.pdf?token=eyJ...',
        ),
      ).toBe(true);
    });

    it('returns false for public Supabase URLs', () => {
      expect(
        isSignedAddress(
          'https://abc.supabase.co/storage/v1/object/public/attachments/file.pdf',
        ),
      ).toBe(false);
    });

    it('returns false for non-Supabase URLs', () => {
      expect(isSignedAddress('https://example.com/report.pdf')).toBe(false);
    });

    it.each([
      '/api/storage/v1/object/sign/attachments/a.pdf?token=t', 'https://omen.example/api/storage/v1/object/sign/attachments/a.pdf',
    ])('returns true for the links of the own server: %s', (href) => {
      expect(isSignedAddress(href)).toBe(true);
    });

    it.each([
      '//evil.example/storage/v1/object/sign/a', '\\\\evil.example\\storage/v1/object/sign/a', '/\\evil.example/storage/v1/object/sign/a',
      '/\t/evil.example/storage/v1/object/sign/a', 'javascript:/storage/v1/object/sign/a', 'data:/storage/v1/object/sign/a',
      'blob:http://localhost:3000/storage/v1/object/sign/a', 'ftp://evil.example/storage/v1/object/sign/a', 'storage/v1/object/sign/a',
    ])('returns false for %j', (href) => {
      expect(isSignedAddress(href)).toBe(false);
    });

    it('returns false for undefined and empty', () => {
      expect(isSignedAddress(undefined)).toBe(false);
      expect(isSignedAddress('')).toBe(false);
    });
  });

  describe('suggestedDownloadFilename', () => {
    it('returns last path segment decoded', () => {
      expect(suggestedDownloadFilename('https://x.com/a/b/my%20file.pdf')).toBe('my file.pdf');
    });
  });
});
