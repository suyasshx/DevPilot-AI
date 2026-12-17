import React from 'react';

/** Static placeholder blocks shaped like the content that is loading (no shimmer). */
export const Skeleton: React.FC<{ width?: number | string; height?: number; radius?: number; className?: string }> = ({
  width = '100%',
  height = 16,
  radius = 6,
  className = '',
}) => <span className={`skeleton ${className}`} style={{ width, height, borderRadius: radius }} aria-hidden="true" />;

export const PageSkeleton: React.FC = () => (
  <div className="page" aria-busy="true" aria-label="Loading">
    <div>
      <Skeleton width={180} height={28} />
      <div style={{ height: 12 }} />
      <Skeleton width="min(520px, 80%)" height={14} />
    </div>
    <div className="grid-stats">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="stat">
          <Skeleton width={96} height={12} />
          <div style={{ height: 12 }} />
          <Skeleton width={56} height={28} />
        </div>
      ))}
    </div>
    <div className="card">
      <Skeleton width={140} height={14} />
      <div style={{ height: 20 }} />
      <Skeleton height={180} radius={8} />
    </div>
  </div>
);
