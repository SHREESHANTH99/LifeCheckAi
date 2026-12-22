"use client";

import { motion } from "framer-motion";

interface LoadingPulseProps {
  text?: string;
  inline?: boolean;
}

export function LoadingPulse({ text = "Checking latest conditions...", inline = false }: LoadingPulseProps) {
  if (inline) {
    return (
      <div role="status" className="flex flex-col items-center justify-center gap-4 py-12">
        <motion.div
          className="h-12 w-12 rounded-full border-2 border-accent-primary/40 bg-accent-primary/15"
          animate={{ scale: [1, 1.12, 1], opacity: [0.55, 1, 0.55] }}
          transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut" }}
        />
        <p className="text-sm text-text-secondary">{text}</p>
      </div>
    );
  }

  return (
    <div role="status" className="fixed inset-0 z-50 flex flex-col items-center justify-center bg-bg-primary/90 backdrop-blur-sm">
      <motion.div
        className="h-16 w-16 rounded-full border-2 border-accent-primary/40 bg-accent-primary/15"
        animate={{ scale: [1, 1.12, 1], opacity: [0.55, 1, 0.55] }}
        transition={{ duration: 1.8, repeat: Infinity, ease: "easeInOut" }}
      />
      <p className="mt-5 text-sm text-text-secondary">{text}</p>
    </div>
  );
}
