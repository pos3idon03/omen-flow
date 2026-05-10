import React from 'react';
import InfoTooltip from './InfoTooltip';

interface InputProps extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  tooltip?: string;
}

export default function Input({ label, tooltip, className = '', id, ...props }: InputProps) {
  const inputId = id || label?.toLowerCase().replace(/\s+/g, '-');
  return (
    <div className="flex flex-col gap-1.5">
      {label && (
        <label htmlFor={inputId} className="text-sm text-spotify-silver font-medium inline-flex items-center">
          {label}
          {tooltip && <InfoTooltip text={tooltip} />}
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
