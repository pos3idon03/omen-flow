import React from 'react';

interface TextAreaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string;
  /** When true, the field grows to fill available space in a flex container (equal height with siblings). */
  fill?: boolean;
}

export default function TextArea({ label, className = '', id, fill, ...props }: TextAreaProps) {
  const textareaId = id || label?.toLowerCase().replace(/\s+/g, '-');
  const wrapperClass = `flex flex-col gap-1.5 ${fill ? 'flex-1 min-h-0' : ''}`;
  const textareaClass = `spotify-input w-full resize-y ${fill ? 'flex-1 min-h-0' : 'min-h-[80px]'} ${className}`;
  return (
    <div className={wrapperClass}>
      {label && (
        <label htmlFor={textareaId} className="text-sm text-spotify-silver font-medium shrink-0">
          {label}
        </label>
      )}
      <textarea
        id={textareaId}
        className={textareaClass}
        {...props}
      />
    </div>
  );
}
