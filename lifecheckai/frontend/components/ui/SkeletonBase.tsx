import React from "react";

type SkeletonBaseProps = React.HTMLAttributes<HTMLDivElement>;

export function SkeletonBase({ className = "", ...props }: SkeletonBaseProps) {
  return (
    <div
      className={`animate-pulse rounded-card border border-border-default bg-bg-secondary ${className}`}
      {...props}
    />
  );
}
