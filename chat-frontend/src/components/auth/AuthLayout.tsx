import React from 'react';

interface AuthLayoutProps {
  title: string;
  subtitle: string;
  children: React.ReactNode;
}

export default function AuthLayout({ title, subtitle, children }: AuthLayoutProps) {
  return (
    <div className="min-h-screen flex flex-col md:flex-row">
      {/* Left branded panel */}
      <div className="relative md:w-1/2 flex flex-col items-center justify-center overflow-hidden bg-gradient-to-br from-[#7C3AED] to-[#8B5CF6] px-8 py-16 md:py-0">
        {/* Decorative elements */}
        <div className="absolute top-12 left-16 h-3 w-3 rounded-full border border-white/40" />
        <div className="absolute top-10 right-24 text-white/30 text-2xl font-light select-none">+</div>
        <div className="absolute bottom-20 left-12 h-3 w-3 rounded-full border border-white/40" />
        <div className="absolute bottom-32 right-16 text-white/30 text-2xl font-light select-none">+</div>
        <div className="absolute top-24 right-10 grid grid-cols-4 gap-1">
          {Array.from({ length: 16 }).map((_, i) => (
            <div key={i} className="h-1 w-1 rounded-full bg-white/20" />
          ))}
        </div>
        {/* Abstract wavy shape at bottom-right */}
        <div className="absolute -bottom-10 -right-10 h-48 w-48 rounded-full bg-white/5" />
        <div className="absolute -bottom-6 -right-4 h-36 w-36 rounded-full bg-white/5" />

        {/* Branding content */}
        <div className="relative z-10 text-center">
          <h1 className="text-6xl md:text-7xl font-display text-white tracking-wide mb-6">
            OMEN
          </h1>
          <h2 className="text-2xl md:text-3xl font-bold text-white mb-3">
            {title}
          </h2>
          <p className="text-white/80 text-base md:text-lg max-w-xs mx-auto font-text">
            {subtitle}
          </p>
        </div>
      </div>

      {/* Right form panel */}
      <div className="md:w-1/2 flex items-center justify-center bg-white px-6 py-12 md:py-0">
        <div className="w-full max-w-md">
          {children}
        </div>
      </div>
    </div>
  );
}
