import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';
import { describe, expect, it } from 'vitest';
import DocumentReadingProgress from '../DocumentReadingProgress';
import type { DocumentProgress } from '../../../types/execution';

describe('DocumentReadingProgress', () => {
  it('renders filename and progress label', () => {
    const progress: DocumentProgress = {
      filename: 'report.pdf',
      step: 'reading_pages',
      progress: 0.5,
      page: 3,
      totalPages: 6,
      method: 'pymupdf',
      done: false,
    };
    render(<DocumentReadingProgress progress={progress} />);
    expect(screen.getByText('report.pdf')).toBeInTheDocument();
    expect(screen.getByText('Reading pages…')).toBeInTheDocument();
    expect(screen.getByText('(3/6)')).toBeInTheDocument();
    expect(screen.getByText('PyMuPDF')).toBeInTheDocument();
  });

  it('shows PaddleOCR label when method is paddleocr', () => {
    const progress: DocumentProgress = {
      filename: 'scan.pdf',
      step: 'ocr_processing',
      progress: 0.3,
      method: 'paddleocr',
      done: false,
    };
    render(<DocumentReadingProgress progress={progress} />);
    expect(screen.getByText('PaddleOCR')).toBeInTheDocument();
    expect(screen.getByText('Running OCR…')).toBeInTheDocument();
  });

  it('has a plain label for the method that the server chooses itself', () => {
    render(<DocumentReadingProgress progress={{ filename: 'a.pdf', step: 'processing', progress: 0, method: 'auto', done: false }} />);
    expect(screen.getByText('Automatic')).toBeInTheDocument();
  });

  it('renders progress bar width based on progress value', () => {
    const progress: DocumentProgress = {
      filename: 'doc.pdf',
      step: 'reading_pages',
      progress: 0.75,
      done: false,
    };
    const { container } = render(<DocumentReadingProgress progress={progress} />);
    const bar = container.querySelector('.bg-spotify-green.h-1');
    expect(bar).toHaveStyle({ width: '75%' });
  });
});
