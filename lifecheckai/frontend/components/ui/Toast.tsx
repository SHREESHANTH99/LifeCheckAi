"use client";

import { useEffect, useState } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { CheckCircle, AlertTriangle, AlertOctagon, Info, X } from "lucide-react";

export type ToastType = "success" | "error" | "warning" | "info";

interface Toast {
  id: string;
  type: ToastType;
  message: string;
}

const toastConfig: Record<ToastType, { icon: typeof CheckCircle; color: string; bg: string; border: string }> = {
  success: { icon: CheckCircle, color: "text-safe", bg: "bg-bg-card/95", border: "border-safe/35" },
  error: { icon: AlertOctagon, color: "text-danger", bg: "bg-bg-card/95", border: "border-danger/35" },
  warning: { icon: AlertTriangle, color: "text-warning", bg: "bg-bg-card/95", border: "border-warning/35" },
  info: { icon: Info, color: "text-accent-primary", bg: "bg-bg-card/95", border: "border-accent-primary/35" },
};

type ToastListener = (toast: Toast) => void;
const listeners: Set<ToastListener> = new Set();

export function showToast(type: ToastType, message: string) {
  const toast: Toast = { id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`, type, message };
  listeners.forEach((fn) => fn(toast));
}

export function ToastContainer() {
  const [toasts, setToasts] = useState<Toast[]>([]);

  useEffect(() => {
    const handler: ToastListener = (toast) => {
      setToasts((prev) => [...prev, toast]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== toast.id));
      }, 4500);
    };
    listeners.add(handler);
    return () => {
      listeners.delete(handler);
    };
  }, []);

  const removeToast = (id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  };

  return (
    <div aria-live="polite" className="fixed right-4 top-20 z-[100] flex max-w-sm flex-col gap-2.5">
      <AnimatePresence>
        {toasts.map((toast) => {
          const config = toastConfig[toast.type];
          const Icon = config.icon;
          return (
            <motion.div
              key={toast.id}
              role="status"
              initial={{ opacity: 0, x: 40, scale: 0.96 }}
              animate={{ opacity: 1, x: 0, scale: 1 }}
              exit={{ opacity: 0, x: 40, scale: 0.96 }}
              transition={{ duration: 0.2 }}
              className={`flex items-center gap-3 rounded-xl border px-4 py-3 shadow-xl backdrop-blur-md ${config.bg} ${config.border}`}
            >
              <Icon size={17} className={`shrink-0 ${config.color}`} aria-hidden="true" />
              <p className="flex-1 text-sm text-text-primary">{toast.message}</p>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={() => removeToast(toast.id)}
                className="rounded p-1 text-text-muted transition-colors hover:text-text-primary"
              >
                <X size={14} aria-hidden="true" />
              </button>
            </motion.div>
          );
        })}
      </AnimatePresence>
    </div>
  );
}
