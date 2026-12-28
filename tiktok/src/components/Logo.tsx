import { useId } from "react";

// CleoCuts brand mark, copied from web/src/components/Logo.tsx. Do not redraw.
export const LogoMark: React.FC<{ size: number }> = ({ size }) => {
  // Two marks in one frame need their own gradient ids.
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" fill="none">
      <defs>
        <linearGradient id={`${id}b`} x1="4" y1="4" x2="28" y2="28">
          <stop offset="0%" stopColor="#e9d5ff" />
          <stop offset="50%" stopColor="#a78bfa" />
          <stop offset="100%" stopColor="#6d28d9" />
        </linearGradient>
        <radialGradient id={`${id}s`} cx="0.35" cy="0.35" r="0.75">
          <stop offset="0%" stopColor="#faf5ff" />
          <stop offset="40%" stopColor="#d8b4fe" />
          <stop offset="100%" stopColor="#7c3aed" />
        </radialGradient>
        <radialGradient id={`${id}g`} cx="0.5" cy="0.5" r="0.5">
          <stop offset="0%" stopColor="rgba(196,181,253,0.55)" />
          <stop offset="100%" stopColor="rgba(196,181,253,0)" />
        </radialGradient>
      </defs>
      <circle cx="20" cy="16" r="5.5" fill={`url(#${id}g)`} />
      <path
        d="M24.5 9.5C22.4 6.8 19.4 5 16 5C9.9 5 5 9.9 5 16C5 22.1 9.9 27 16 27C19.4 27 22.4 25.2 24.5 22.5"
        stroke={`url(#${id}b)`}
        strokeWidth="3.75"
        strokeLinecap="round"
        strokeLinejoin="round"
        fill="none"
      />
      <circle cx="20" cy="15.5" r="2.6" fill={`url(#${id}s)`} />
    </svg>
  );
};
