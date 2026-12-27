import React from "react";

interface TwiggyLogoProps {
  className?: string;
}

export const TwiggyLogo: React.FC<TwiggyLogoProps> = ({ className = "w-10 h-10" }) => {
  return (
    <svg
      viewBox="0 0 64 64"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-label="Twiggy Genie Logo"
    >
      <defs>
        <linearGradient id="tg-bg" x1="6" y1="6" x2="58" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FF7A1A" />
          <stop offset="55%" stopColor="#F43F5E" />
          <stop offset="100%" stopColor="#9A3412" />
        </linearGradient>
        <linearGradient id="tg-steam" x1="32" y1="7" x2="45" y2="25" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#FEF08A" />
          <stop offset="100%" stopColor="#FDBA74" />
        </linearGradient>
      </defs>

      <rect x="3" y="3" width="58" height="58" rx="16" fill="url(#tg-bg)" />
      <rect x="4.5" y="4.5" width="55" height="55" rx="14.5" stroke="white" strokeOpacity="0.22" />

      <path d="M32 23C32 16 37 11 45 10C43 17 39 22 32 23Z" fill="url(#tg-steam)" />
      <path d="M31 23C27 19 24 15 24 11C28 12 31 16 31 23Z" fill="#FFF7ED" fillOpacity="0.85" />
      <circle cx="46.5" cy="10" r="2" fill="#FEF9C3" />
      <circle cx="32" cy="24.5" r="2.7" fill="#FFF7ED" />

      <path d="M14 44C14 33.5 22 26 32 26C42 26 50 33.5 50 44H14Z" fill="#FFF7ED" />

      <path
        d="M25.5 32.5V37.2M27.3 32.5V37.2M29.1 32.5V37.2M27.3 37.2V42"
        stroke="#EA580C"
        strokeWidth="1.7"
        strokeLinecap="round"
      />
      <ellipse cx="36.8" cy="34.8" rx="2.3" ry="3" fill="#EA580C" />
      <path d="M36.8 37.8V42" stroke="#EA580C" strokeWidth="1.9" strokeLinecap="round" />

      <path
        d="M10.5 47.2C10.5 46.1 11.4 45.2 12.5 45.2H51.5C52.6 45.2 53.5 46.1 53.5 47.2C53.5 49.4 51.7 51 49.5 51H14.5C12.3 51 10.5 49.4 10.5 47.2Z"
        fill="#FFEDD5"
      />
    </svg>
  );
};