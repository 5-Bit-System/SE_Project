import React from 'react';

export function AmbientBackground() {
  return (
    <div className="ambient-background" aria-hidden="true">
      <div className="ambient-mesh" />
      <span className="ambient-orb ambient-violet" />
      <span className="ambient-orb ambient-cyan" />
      <span className="ambient-orb ambient-rose" />
      <div className="ambient-dust" />
    </div>
  );
}
