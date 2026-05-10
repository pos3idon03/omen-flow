import { useCallback, useState } from 'react';
import { ExternalLink, Image, Loader2, Mail, Settings } from 'lucide-react';
import { SiTelegram } from 'react-icons/si';
import { FaLinkedin } from 'react-icons/fa6';
import type { ApprovalContentPreview as ContentPreview } from '../../types/approval';
import { refreshSignedUrl } from '../../api/chat';
import MarkdownContent from '../shared/MarkdownContent';

const IMAGE_EXTENSIONS = /\.(jpe?g|png|gif|webp|svg)(\?|$)/i;
const VIDEO_EXTENSIONS = /\.(mp4|webm|mov|avi|mkv)(\?|$)/i;
const MEDIA_KEY_HINTS = /image|photo|thumbnail|video|media|src/i;

function classifyMediaUrl(key: string, value: string): 'image' | 'video' | null {
  if (!value.startsWith('http://') && !value.startsWith('https://')) return null;
  const path = value.split('?')[0];
  if (IMAGE_EXTENSIONS.test(path)) return 'image';
  if (VIDEO_EXTENSIONS.test(path)) return 'video';
  if (!MEDIA_KEY_HINTS.test(key)) return null;
  if (/video/i.test(key)) return 'video';
  return 'image';
}

interface ApprovalContentPreviewProps {
  preview: ContentPreview;
  description?: string;
}

export default function ApprovalContentPreview({ preview, description }: ApprovalContentPreviewProps) {
  switch (preview.type) {
    case 'linkedin_post':
      return <LinkedInPreview preview={preview} />;
    case 'email':
      return <EmailPreview preview={preview} />;
    case 'telegram_message':
      return <TelegramPreview preview={preview} />;
    case 'review':
      return <ReviewPreview description={description} />;
    case 'generic':
      return <GenericPreview preview={preview} />;
    default:
      return <ReviewPreview description={description} />;
  }
}

function LinkedInPreview({ preview }: { preview: ContentPreview }) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-xs text-spotify-lightgray">
        <FaLinkedin size={14} className="text-[#0A66C2]" />
        <span className="font-medium">LinkedIn Post Preview</span>
        {preview.visibility && (
          <span className="ml-auto bg-spotify-gray/50 px-2 py-0.5 rounded text-[10px]">
            {preview.visibility}
          </span>
        )}
      </div>

      {preview.text && (
        <div className="bg-spotify-black/30 rounded-lg p-4 text-sm text-spotify-silver leading-relaxed whitespace-pre-wrap">
          {preview.text}
        </div>
      )}

      {preview.image_url && (
        <MediaRenderer url={preview.image_url} type="image" alt={preview.alt_text} />
      )}

      {preview.video_url && (
        <MediaRenderer url={preview.video_url} type="video" />
      )}

      {preview.article_url && (
        <div className="flex items-center gap-2 bg-spotify-gray/20 rounded-lg p-3 text-xs">
          <span className="text-spotify-lightgray">Article:</span>
          <a
            href={preview.article_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-spotify-silver hover:text-spotify-white break-all underline"
          >
            {preview.article_title || preview.article_url}
          </a>
        </div>
      )}
    </div>
  );
}

function EmailPreview({ preview }: { preview: ContentPreview }) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-xs text-spotify-lightgray">
        <Mail size={14} className="text-spotify-yellow" />
        <span className="font-medium">Email Preview</span>
      </div>

      <div className="space-y-2 bg-spotify-black/30 rounded-lg p-4">
        {preview.to && (
          <div className="flex gap-2 text-xs">
            <span className="text-spotify-lightgray font-medium w-16 shrink-0">To:</span>
            <span className="text-spotify-silver">{preview.to}</span>
          </div>
        )}
        {preview.subject && (
          <div className="flex gap-2 text-xs">
            <span className="text-spotify-lightgray font-medium w-16 shrink-0">Subject:</span>
            <span className="text-spotify-white font-medium">{preview.subject}</span>
          </div>
        )}
        {preview.body && (
          <div className="pt-2 mt-2 border-t border-spotify-gray/30 text-sm text-spotify-silver leading-relaxed whitespace-pre-wrap">
            {preview.body}
          </div>
        )}
      </div>
    </div>
  );
}

function TelegramPreview({ preview }: { preview: ContentPreview }) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-xs text-spotify-lightgray">
        <SiTelegram size={14} className="text-[#26A5E4]" />
        <span className="font-medium">Telegram Message Preview</span>
        {preview.chat_id && (
          <span className="ml-auto bg-spotify-gray/50 px-2 py-0.5 rounded text-[10px]">
            Chat: {preview.chat_id}
          </span>
        )}
      </div>

      {preview.text && (
        <div className="bg-spotify-black/30 rounded-lg p-4 text-sm text-spotify-silver leading-relaxed whitespace-pre-wrap">
          {preview.text}
        </div>
      )}

      {preview.image_url && (
        <MediaRenderer url={preview.image_url} type="image" alt="Telegram photo" />
      )}

      {preview.video_url && (
        <MediaRenderer url={preview.video_url} type="video" />
      )}
    </div>
  );
}

function ReviewPreview({ description }: { description?: string }) {
  if (!description) {
    return (
      <p className="text-sm text-spotify-lightgray italic">No description provided.</p>
    );
  }

  return (
    <div className="bg-spotify-black/30 rounded-lg p-4 text-sm text-spotify-silver leading-relaxed max-h-[50vh] overflow-y-auto">
      <MarkdownContent text={description} />
    </div>
  );
}

function GenericPreview({ preview }: { preview: ContentPreview }) {
  const args = preview.args;
  if (!args || Object.keys(args).length === 0) {
    return (
      <p className="text-sm text-spotify-lightgray italic">No details available.</p>
    );
  }

  const textArgs: [string, string][] = [];
  const mediaArgs: { key: string; url: string; type: 'image' | 'video' }[] = [];

  for (const [key, value] of Object.entries(args)) {
    const mediaType = classifyMediaUrl(key, value);
    if (mediaType) {
      mediaArgs.push({ key, url: value, type: mediaType });
    } else {
      textArgs.push([key, value]);
    }
  }

  return (
    <div className="space-y-3">
      <div className="flex items-center gap-2 text-xs text-spotify-lightgray">
        <Settings size={14} />
        <span className="font-medium">Action Parameters</span>
      </div>

      {textArgs.length > 0 && (
        <div className="bg-spotify-black/30 rounded-lg divide-y divide-spotify-gray/20">
          {textArgs.map(([key, value]) => (
            <div key={key} className="flex gap-3 px-4 py-2.5 text-xs">
              <span className="text-spotify-lightgray font-medium min-w-[100px] shrink-0">
                {key.replace(/_/g, ' ')}
              </span>
              <span className="text-spotify-silver break-all">{value}</span>
            </div>
          ))}
        </div>
      )}

      {mediaArgs.map(({ key, url, type }) => (
        <div key={key} className="space-y-1.5">
          <span className="text-xs text-spotify-lightgray font-medium">
            {key.replace(/_/g, ' ')}
          </span>
          <MediaRenderer url={url} type={type} />
        </div>
      ))}
    </div>
  );
}


const SUPABASE_SIGNED_URL_PATTERN = /\/storage\/v1\/object\/sign\//;

function MediaRenderer({
  url,
  type,
  alt,
}: {
  url: string;
  type: 'image' | 'video';
  alt?: string;
}) {
  const [failed, setFailed] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [activeUrl, setActiveUrl] = useState(url);

  const isSupabaseSigned = SUPABASE_SIGNED_URL_PATTERN.test(url);

  const handleLoadError = useCallback(async () => {
    if (!isSupabaseSigned || refreshing) {
      setFailed(true);
      return;
    }
    setRefreshing(true);
    try {
      const freshUrl = await refreshSignedUrl({ signedUrl: url });
      setActiveUrl(freshUrl);
      setRefreshing(false);
    } catch {
      setFailed(true);
      setRefreshing(false);
    }
  }, [url, isSupabaseSigned, refreshing]);

  const handleLinkClick = useCallback(async (e: React.MouseEvent<HTMLAnchorElement>) => {
    if (!isSupabaseSigned) return;
    e.preventDefault();
    try {
      const freshUrl = await refreshSignedUrl({ signedUrl: activeUrl });
      window.open(freshUrl, '_blank', 'noopener,noreferrer');
    } catch {
      window.open(activeUrl, '_blank', 'noopener,noreferrer');
    }
  }, [activeUrl, isSupabaseSigned]);

  return (
    <div className="rounded-lg overflow-hidden border border-spotify-gray/30">
      {type === 'image' && !failed && !refreshing && (
        <img
          src={activeUrl}
          alt={alt || 'Attached image'}
          className="w-full max-h-80 object-contain bg-spotify-black/20"
          onError={handleLoadError}
        />
      )}

      {type === 'video' && !failed && !refreshing && (
        <video
          src={activeUrl}
          controls
          className="w-full max-h-80 bg-spotify-black/20"
          onError={handleLoadError}
        >
          Your browser does not support the video tag.
        </video>
      )}

      {refreshing && (
        <div className="flex items-center gap-2 p-4 text-xs text-spotify-lightgray">
          <Loader2 size={14} className="animate-spin" />
          <span>Refreshing {type === 'image' ? 'image' : 'video'} link...</span>
        </div>
      )}

      {failed && (
        <div className="flex items-center gap-2 p-4 text-xs text-spotify-lightgray">
          <Image size={14} />
          <span>{type === 'image' ? 'Image' : 'Video'} could not be loaded</span>
        </div>
      )}

      {alt && !failed && !refreshing && (
        <div className="px-3 py-2 text-[11px] text-spotify-lightgray bg-spotify-gray/20 border-t border-spotify-gray/20">
          Alt: {alt}
        </div>
      )}

      <a
        href={activeUrl}
        onClick={handleLinkClick}
        target="_blank"
        rel="noopener noreferrer"
        className="flex items-center gap-1.5 px-3 py-2 text-[11px] text-spotify-silver hover:text-spotify-white
          bg-spotify-gray/20 border-t border-spotify-gray/20 transition-colors"
      >
        <ExternalLink size={10} />
        <span className="break-all">{activeUrl}</span>
      </a>
    </div>
  );
}
