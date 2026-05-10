import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { vi } from 'vitest';
import ApprovalContentPreview from '../ApprovalContentPreview';
import type { ApprovalContentPreview as ContentPreview } from '../../../types/approval';

vi.mock('../../shared/MarkdownContent', () => ({
  default: ({ text }: { text: string }) => <div data-testid="markdown">{text}</div>,
}));

const mockRefreshSignedUrl = vi.fn();
vi.mock('../../../api/chat', () => ({
  refreshSignedUrl: (...args: unknown[]) => mockRefreshSignedUrl(...args),
}));

describe('ApprovalContentPreview', () => {
  describe('LinkedInPreview', () => {
    it('renders an image when image_url is present', () => {
      const preview: ContentPreview = {
        type: 'linkedin_post',
        text: 'Post text',
        image_url: 'https://example.com/photo.png',
        alt_text: 'A nice photo',
      };
      render(<ApprovalContentPreview preview={preview} />);

      const img = screen.getByRole('img', { name: 'A nice photo' });
      expect(img).toHaveAttribute('src', 'https://example.com/photo.png');
      expect(screen.getByText('Alt: A nice photo')).toBeInTheDocument();
    });

    it('renders a video when video_url is present', () => {
      const preview: ContentPreview = {
        type: 'linkedin_post',
        text: 'Check this video',
        video_url: 'https://example.com/clip.mp4',
      };
      const { container } = render(<ApprovalContentPreview preview={preview} />);

      const video = container.querySelector('video');
      expect(video).toBeTruthy();
      expect(video!.getAttribute('src')).toBe('https://example.com/clip.mp4');
      expect(video!.hasAttribute('controls')).toBe(true);
    });
  });

  describe('TelegramPreview', () => {
    it('renders an image when image_url is present', () => {
      const preview: ContentPreview = {
        type: 'telegram_message',
        text: 'Telegram msg',
        image_url: 'https://example.com/tg-photo.jpg',
      };
      render(<ApprovalContentPreview preview={preview} />);

      const img = screen.getByRole('img', { name: 'Telegram photo' });
      expect(img).toHaveAttribute('src', 'https://example.com/tg-photo.jpg');
    });

    it('renders a video when video_url is present', () => {
      const preview: ContentPreview = {
        type: 'telegram_message',
        text: 'Watch this',
        video_url: 'https://example.com/tg-video.mp4',
      };
      const { container } = render(<ApprovalContentPreview preview={preview} />);

      const video = container.querySelector('video');
      expect(video).toBeTruthy();
      expect(video!.getAttribute('src')).toBe('https://example.com/tg-video.mp4');
    });
  });

  describe('GenericPreview – media rendering', () => {
    it('renders an image for args with image URL (by extension)', () => {
      const preview: ContentPreview = {
        type: 'generic',
        args: {
          text: 'Some description',
          image_url: 'https://storage.example.com/outputs/photo.png?token=abc123',
        },
      };
      render(<ApprovalContentPreview preview={preview} />);

      expect(screen.getByText('Some description')).toBeInTheDocument();
      const img = screen.getByRole('img');
      expect(img).toHaveAttribute(
        'src',
        'https://storage.example.com/outputs/photo.png?token=abc123',
      );
    });

    it('renders a video for args with video URL (by extension)', () => {
      const preview: ContentPreview = {
        type: 'generic',
        args: {
          title: 'Demo clip',
          video_file: 'https://cdn.example.com/media/demo.mp4',
        },
      };
      const { container } = render(<ApprovalContentPreview preview={preview} />);

      expect(screen.getByText('Demo clip')).toBeInTheDocument();
      const video = container.querySelector('video');
      expect(video).toBeTruthy();
      expect(video!.getAttribute('src')).toBe('https://cdn.example.com/media/demo.mp4');
    });

    it('renders image for key-hinted media URL without extension', () => {
      const preview: ContentPreview = {
        type: 'generic',
        args: {
          thumbnail: 'https://storage.example.com/thumb/abc123',
        },
      };
      render(<ApprovalContentPreview preview={preview} />);

      const img = screen.getByRole('img');
      expect(img).toHaveAttribute('src', 'https://storage.example.com/thumb/abc123');
    });

    it('renders non-media args as text', () => {
      const preview: ContentPreview = {
        type: 'generic',
        args: {
          title: 'My Title',
          status: 'active',
        },
      };
      render(<ApprovalContentPreview preview={preview} />);

      expect(screen.getByText('My Title')).toBeInTheDocument();
      expect(screen.getByText('active')).toBeInTheDocument();
      expect(screen.queryByRole('img')).not.toBeInTheDocument();
    });

    it('shows clickable URL link below the rendered media', () => {
      const url = 'https://storage.example.com/outputs/photo.png';
      const preview: ContentPreview = {
        type: 'generic',
        args: { image_url: url },
      };
      render(<ApprovalContentPreview preview={preview} />);

      const link = screen.getByRole('link');
      expect(link).toHaveAttribute('href', url);
      expect(link).toHaveAttribute('target', '_blank');
    });

    it('shows fallback on image load error', () => {
      const preview: ContentPreview = {
        type: 'generic',
        args: {
          image_url: 'https://storage.example.com/broken.png',
        },
      };
      render(<ApprovalContentPreview preview={preview} />);

      const img = screen.getByRole('img');
      fireEvent.error(img);

      expect(screen.getByText('Image could not be loaded')).toBeInTheDocument();
    });

    it('shows fallback on video load error', () => {
      const preview: ContentPreview = {
        type: 'generic',
        args: {
          video_url: 'https://storage.example.com/broken.mp4',
        },
      };
      const { container } = render(<ApprovalContentPreview preview={preview} />);

      const video = container.querySelector('video');
      expect(video).toBeTruthy();
      fireEvent.error(video!);

      expect(screen.getByText('Video could not be loaded')).toBeInTheDocument();
    });
  });

  describe('ReviewPreview', () => {
    it('renders markdown description', () => {
      const preview: ContentPreview = { type: 'review' };
      render(<ApprovalContentPreview preview={preview} description="Review this **content**" />);

      expect(screen.getByText('Review this **content**')).toBeInTheDocument();
    });

    it('shows placeholder when no description', () => {
      const preview: ContentPreview = { type: 'review' };
      render(<ApprovalContentPreview preview={preview} />);

      expect(screen.getByText('No description provided.')).toBeInTheDocument();
    });
  });

  describe('MediaRenderer – signed URL refresh', () => {
    beforeEach(() => {
      mockRefreshSignedUrl.mockReset();
    });

    it('refreshes a Supabase signed URL on image load error', async () => {
      const expiredUrl =
        'https://host.supabase.co/storage/v1/object/sign/attachments/img.png?token=expired';
      const freshUrl =
        'https://host.supabase.co/storage/v1/object/sign/attachments/img.png?token=fresh';
      mockRefreshSignedUrl.mockResolvedValueOnce(freshUrl);

      const preview: ContentPreview = {
        type: 'linkedin_post',
        text: 'Post',
        image_url: expiredUrl,
      };
      render(<ApprovalContentPreview preview={preview} />);

      const img = screen.getByRole('img', { name: 'Attached image' });
      fireEvent.error(img);

      await waitFor(() => {
        expect(mockRefreshSignedUrl).toHaveBeenCalledWith({ signedUrl: expiredUrl });
      });

      await waitFor(() => {
        const refreshedImg = screen.getByRole('img', { name: 'Attached image' });
        expect(refreshedImg).toHaveAttribute('src', freshUrl);
      });
    });

    it('shows fallback when refresh also fails', async () => {
      const expiredUrl =
        'https://host.supabase.co/storage/v1/object/sign/attachments/img.png?token=expired';
      mockRefreshSignedUrl.mockRejectedValueOnce(new Error('refresh failed'));

      const preview: ContentPreview = {
        type: 'linkedin_post',
        text: 'Post',
        image_url: expiredUrl,
      };
      render(<ApprovalContentPreview preview={preview} />);

      const img = screen.getByRole('img', { name: 'Attached image' });
      fireEvent.error(img);

      await waitFor(() => {
        expect(screen.getByText('Image could not be loaded')).toBeInTheDocument();
      });
    });

    it('does not attempt refresh for non-Supabase URLs', () => {
      const preview: ContentPreview = {
        type: 'generic',
        args: { image_url: 'https://cdn.example.com/photo.png' },
      };
      render(<ApprovalContentPreview preview={preview} />);

      const img = screen.getByRole('img');
      fireEvent.error(img);

      expect(mockRefreshSignedUrl).not.toHaveBeenCalled();
      expect(screen.getByText('Image could not be loaded')).toBeInTheDocument();
    });
  });
});
