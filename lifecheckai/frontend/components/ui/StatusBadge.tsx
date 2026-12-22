"use client";

import { motion } from "framer-motion";

type Status = "SAFE" | "CAUTION" | "UNSAFE" | "UNKNOWN";

interface StatusBadgeProps {
  status: Status;
  label?: string;
  className?: string;
}

const statusConfig: Record<Status, { bg: string; border: string; text: string; dot: string }> = {
  SAFE: {
    bg: "bg-safe/10",
    border: "border-safe/35",
    text: "text-safe",
    dot: "bg-safe",
  },
  CAUTION: {
    bg: "bg-warning/10",
    border: "border-warning/35",
    text: "text-warning",
    dot: "bg-warning",
  },
  UNSAFE: {
    bg: "bg-danger/10",
    border: "border-danger/35",
    text: "text-danger",
    dot: "bg-danger",
  },
  UNKNOWN: {
    bg: "bg-bg-secondary",
    border: "border-border-default",
    text: "text-text-secondary",
    dot: "bg-text-muted",
  },
};

export function StatusBadge({ status, label, className = "" }: StatusBadgeProps) {
  const config = statusConfig[status] || statusConfig.UNKNOWN;

  return (
    <span
      className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-semibold ${config.bg} ${config.border} ${config.text} ${className}`}
    >
      <motion.span
        aria-hidden="true"
        className={`h-2 w-2 rounded-full ${config.dot}`}
        animate={{ opacity: [1, 0.45, 1] }}
        transition={{ duration: 2.4, repeat: Infinity, ease: "easeInOut" }}
      />
      {label ?? status}
    </span>
  );
}
