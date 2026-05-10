import React from 'react';
import InfoTooltip from './InfoTooltip';

interface SelectProps extends React.SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  tooltip?: string;
  options: { value: string; label: string }[];
}

export default function Select({
  label,
  tooltip,
  options,
  className = '',
  id,
  ...props
}: SelectProps) {
  const selectId = id || label?.toLowerCase().replace(/\s+/g, '-');
  return (
    <div className="flex flex-col gap-1.5">
      {label && (
        <label htmlFor={selectId} className="text-sm text-spotify-silver font-medium inline-flex items-center">
          {label}
          {tooltip && <InfoTooltip text={tooltip} />}
        </label>
      )}
      <select
        id={selectId}
        className={`spotify-input w-full appearance-none ${className}`}
        {...props}
      >
        {options.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
          </option>
        ))}
      </select>
    </div>
  );
}
