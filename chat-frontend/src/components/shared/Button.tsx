import React from 'react';

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: 'primary' | 'secondary' | 'danger' | 'ghost';
  size?: 'sm' | 'md' | 'lg';
  children: React.ReactNode;
}

const variants: Record<string, string> = {
  primary:
    'bg-spotify-green text-white font-semibold hover:bg-spotify-green-light',
  secondary:
    'bg-transparent border border-spotify-lightgray text-spotify-white hover:border-spotify-white',
  danger:
    'bg-spotify-red text-white font-semibold hover:brightness-110',
  ghost:
    'bg-transparent text-spotify-silver hover:text-spotify-white hover:bg-spotify-gray',
};

const sizes: Record<string, string> = {
  sm: 'px-3 py-1.5 text-xs rounded-full',
  md: 'px-5 py-2 text-sm rounded-full',
  lg: 'px-6 py-2.5 text-base rounded-full',
};

export default function Button({
  variant = 'primary',
  size = 'md',
  children,
  className = '',
  disabled,
  ...props
}: ButtonProps) {
  return (
    <button
      className={`inline-flex min-h-[44px] md:min-h-0 items-center justify-center gap-2 transition-all duration-150
        active:scale-95 disabled:opacity-50 disabled:pointer-events-none
        ${variants[variant]} ${sizes[size]} ${className}`}
      disabled={disabled}
      {...props}
    >
      {children}
    </button>
  );
}
