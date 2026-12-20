import React from 'react';

interface TopBarProps {
  title?: string;
  subtitle?: string;
  children?: React.ReactNode;
}

export default function TopBar({ title, subtitle, children }: TopBarProps) {
  return (
    <header className="min-h-14 bg-spotify-darkgray border-b border-spotify-gray flex flex-wrap items-center px-4 md:px-6 py-2 gap-x-4 gap-y-2 shrink-0">
      {title && (
        <div className="flex min-w-0 max-w-full items-baseline gap-3">
          <h1 className="truncate text-base font-bold text-spotify-white">{title}</h1>
          {subtitle && <span className="text-xs text-spotify-silver">{subtitle}</span>}
        </div>
      )}
      <div className="flex-1" />
      {children}
    </header>
  );
}
