import { describe, it, expect } from 'vitest';
import {
  hashString,
  hasTexture,
  clearTextureCache,
  getTexture,
} from '../game/assetGenerator';

describe('assetGenerator', () => {
  describe('hashString', () => {
    it('returns a non-negative number', () => {
      expect(hashString('test')).toBeGreaterThanOrEqual(0);
    });

    it('is deterministic', () => {
      expect(hashString('agent-1')).toBe(hashString('agent-1'));
    });

    it('gives different results for different strings', () => {
      expect(hashString('alice')).not.toBe(hashString('bob'));
    });

    it('handles empty string', () => {
      expect(hashString('')).toBe(0);
    });

    it('handles special characters', () => {
      expect(hashString('@#$%')).toBeGreaterThanOrEqual(0);
    });

    it('handles long strings', () => {
      const long = 'a'.repeat(1000);
      expect(hashString(long)).toBeGreaterThanOrEqual(0);
    });
  });

  describe('texture cache', () => {
    it('reports no texture after clearing cache', () => {
      clearTextureCache();
      expect(hasTexture('nonexistent')).toBe(false);
    });

    it('returns undefined for missing texture', () => {
      clearTextureCache();
      expect(getTexture('nonexistent')).toBeUndefined();
    });
  });
});
