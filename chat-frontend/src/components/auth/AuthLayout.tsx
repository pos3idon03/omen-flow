import React from 'react';
import { ThemeButton } from '../shared/ThemeToggle';

interface AuthLayoutProps {
  title: string;
  subtitle: string;
  children: React.ReactNode;
}

export default function AuthLayout({ title, subtitle, children }: AuthLayoutProps) {
  return (
    <div className="relative flex min-h-dvh flex-col bg-surface md:flex-row">
      <div className="flex flex-col justify-between gap-6 border-b border-line bg-surface-sunken px-6 py-6 md:w-2/5 md:border-b-0 md:border-r md:p-12">
        <p className="text-lg font-semibold text-ink">OMEN</p>
        <div className="max-w-sm">
          <h2 className="text-2xl font-semibold text-ink md:text-3xl">{title}</h2>
          <p className="mt-2 text-base text-ink-muted">{subtitle}</p>
        </div>
      </div>

      <div className="flex flex-1 items-center justify-center px-6 py-8">
        <div className="animate-rise w-full max-w-sm">{children}</div>
      </div>

      <ThemeButton className="absolute right-4 top-4" />
    </div>
  );
}
