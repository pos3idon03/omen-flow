import React from 'react';

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
}

export default function Input({ label, className = '', id, ...props }: InputProps) {
  const inputId = id || label?.toLowerCase().replace(/\s+/g, '-');
  return (
    <div className="flex flex-col gap-1.5">
      {label && (
        <label htmlFor={inputId} className="text-sm text-spotify-silver font-medium">
          {label}
        </label>
      )}
      <input
        id={inputId}
        className={`spotify-input w-full ${className}`}
        {...props}
      />
    </div>
  );
}
