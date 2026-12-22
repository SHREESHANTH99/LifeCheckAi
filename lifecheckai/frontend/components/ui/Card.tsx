import React from "react";

interface CardProps extends React.HTMLAttributes<HTMLDivElement> {
  interactive?: boolean;
}

export function Card({ interactive = false, className = "", children, ...props }: CardProps) {
  const baseClasses =
    "rounded-card border border-border-default bg-bg-card p-5 shadow-card sm:p-6";
  const interactiveClasses = interactive
    ? "interactive-base cursor-pointer hover:bg-bg-card-hover"
    : "";

  return (
    <div className={`${baseClasses} ${interactiveClasses} ${className}`} {...props}>
      {children}
    </div>
  );
}
