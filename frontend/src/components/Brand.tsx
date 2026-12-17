import React from 'react';

/** The DevPilot AI mark: a checked list, the thing the agent produces. */
export const BrandMark: React.FC<{ size?: number }> = ({ size = 20 }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" aria-hidden="true" className="brand-mark">
    <path d="m3.5 16.5 2 2 3.5-3.5" stroke="var(--accent)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    <path d="m3.5 7.5 2 2 3.5-3.5" stroke="var(--accent)" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
    <path d="M13 7.5h7.5M13 12h7.5M13 16.5h7.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
  </svg>
);

export const Brand: React.FC<{ size?: number }> = ({ size }) => (
  <span className="brand">
    <BrandMark size={size} />
    <span>DevPilot AI</span>
  </span>
);
