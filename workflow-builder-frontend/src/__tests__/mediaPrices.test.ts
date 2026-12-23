import { describe, expect, it } from 'vitest';
import { invalidOptions, mediaValues, optionsToSave, priceText, usd } from '../utils/mediaModels';
import { IMAGE_INFO, VIDEO_INFO } from './modelInfo';

describe('the options of an image or video model', () => {
  it('are the defaults, with what was chosen over them', () => {
    expect(mediaValues(IMAGE_INFO, { resolution: '2K' })).toEqual({ resolution: '2K', quality: 'low' });
  });

  it('leave out one the model does not have, and keep a value it no longer offers as invalid', () => {
    const values = mediaValues(IMAGE_INFO, { duration: 5, resolution: '8K' });
    expect(values).toEqual({ resolution: '8K', quality: 'low' });
    expect(invalidOptions(IMAGE_INFO, values).map((o) => o.name)).toEqual(['resolution']);
  });

  it.each([null, undefined, { ...IMAGE_INFO, found: null, options: [], prices: [] }])('stay as saved while they are not known', (info) => {
    expect(mediaValues(info, { resolution: '8K' })).toEqual({ resolution: '8K' });
  });
});

describe('the options to save', () => {
  it('are only the ones that differ from the defaults of the model', () => {
    expect(optionsToSave(IMAGE_INFO, { resolution: '2K', quality: 'low' })).toEqual({ resolution: '2K' });
    expect(optionsToSave(VIDEO_INFO, { duration: 5, generate_audio: true })).toEqual({ generate_audio: true });
  });

  it('stay while the model is not known, and are none for a vendor without a list', () => {
    const unknown = { ...IMAGE_INFO, found: null, options: [], prices: [] };
    expect(optionsToSave(null, { resolution: '8K' })).toEqual({ resolution: '8K' });
    expect(optionsToSave(unknown, { resolution: '8K' })).toEqual({ resolution: '8K' });
    expect(optionsToSave({ ...unknown, has_list: false }, { resolution: '8K' })).toEqual({});
  });
});

describe('the price', () => {
  it('is the one of the chosen options', () => {
    expect(priceText('image', IMAGE_INFO, { resolution: '2K', quality: 'low' })).toBe('About $0.0225 per image');
  });

  it('of a video is per second times its length, without the noise of floating point', () => {
    expect(priceText('video', VIDEO_INFO, { duration: 5, generate_audio: true })).toBe('About $0.50 per video');
    expect(priceText('video', VIDEO_INFO, { duration: 6, generate_audio: false })).toBe('About $0.42 per video');
  });

  it('of a video without a length is per second', () => {
    expect(priceText('video', VIDEO_INFO, { generate_audio: true })).toBe('About $0.10 per second');
  });

  it('is the one typed in the vendor entry when the provider gives none, else not known', () => {
    const silent = { ...IMAGE_INFO, prices: [] };
    expect(priceText('image', silent, {}, 0.04)).toBe('About $0.04 per image');
    expect(priceText('image', silent, {})).toBeNull();
    expect(priceText('image', IMAGE_INFO, { resolution: '2K', quality: 'high' }, 0.04)).toBeNull();
  });

  it('has at least two decimals', () => {
    expect(usd(0.5)).toBe('$0.50');
    expect(usd(0.01125)).toBe('$0.01125');
  });
});
