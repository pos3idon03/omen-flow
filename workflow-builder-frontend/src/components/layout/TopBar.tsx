import React from 'react';

interface TopBarProps {
  title?: string;
  subtitle?: string;
  children?: React.ReactNode;
}

export default function TopBar({ title, subtitle, children }: TopBarProps) {
  return (
    <header className="h-14 bg-spotify-darkgray border-b border-spotify-gray flex items-center px-6 gap-4 shrink-0">
      {title && (
        <div className="flex items-baseline gap-3">
          <h1 className="text-base font-bold text-spotify-white">{title}</h1>
          {subtitle && <span className="text-xs text-spotify-silver">{subtitle}</span>}
        </div>
      )}
      <div className="flex-1" />
      {children}
    </header>
  );
}
