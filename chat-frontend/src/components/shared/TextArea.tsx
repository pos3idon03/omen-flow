import React from 'react';

interface TextAreaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  label?: string;
}

export default function TextArea({ label, className = '', id, ...props }: TextAreaProps) {
  const textareaId = id || label?.toLowerCase().replace(/\s+/g, '-');
  return (
    <div className="flex flex-col gap-1.5">
      {label && (
        <label htmlFor={textareaId} className="text-sm text-spotify-silver font-medium">
          {label}
        </label>
      )}
      <textarea
        id={textareaId}
        className={`spotify-input w-full resize-y min-h-[80px] ${className}`}
        {...props}
      />
    </div>
  );
}
