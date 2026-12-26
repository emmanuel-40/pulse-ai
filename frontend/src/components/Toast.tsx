import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { CheckCircle2, Info, TriangleAlert, X } from "lucide-react";

type ToastKind = "error" | "success" | "info";

type ToastItem = {
  id: number;
  kind: ToastKind;
  message: string;
};

type ToastContextValue = {
  show: (kind: ToastKind, message: string) => void;
  error: (message: string) => void;
  success: (message: string) => void;
  info: (message: string) => void;
};

const ToastContext = createContext<ToastContextValue | null>(null);

function ToastRow({ item, onClose }: { item: ToastItem; onClose: (id: number) => void }) {
  useEffect(() => {
    const t = window.setTimeout(() => onClose(item.id), 4500);
    return () => window.clearTimeout(t);
  }, [item.id, onClose]);

  const styles =
    item.kind === "error"
      ? "border-rose-400/30 bg-rose-950/90 text-rose-50"
      : item.kind === "success"
        ? "border-emerald-400/30 bg-emerald-950/90 text-emerald-50"
        : "border-sky-400/30 bg-slate-950/95 text-slate-50";

  const Icon = item.kind === "error" ? TriangleAlert : item.kind === "success" ? CheckCircle2 : Info;

  return (
    <div className={`pointer-events-auto flex w-full items-start gap-3 rounded-xl border px-4 py-3 shadow-2xl shadow-black/30 backdrop-blur ${styles}`} role="status" aria-live="polite">
      <Icon className="mt-0.5 h-4 w-4 shrink-0" />
      <p className="flex-1 text-sm leading-5">{item.message}</p>
      <button type="button" onClick={() => onClose(item.id)} className="rounded p-0.5 opacity-70 hover:opacity-100" aria-label="Dismiss message">
        <X className="h-4 w-4" />
      </button>
    </div>
  );
}

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);

  const remove = useCallback((id: number) => {
    setItems((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const show = useCallback((kind: ToastKind, message: string) => {
    const msg = (message || "").trim();
    if (!msg) return;
    setItems((prev) => [...prev.slice(-2), { id: Date.now() + Math.floor(Math.random() * 1000), kind, message: msg }]);
  }, []);

  const value = useMemo<ToastContextValue>(() => ({
    show,
    error: (message: string) => show("error", message),
    success: (message: string) => show("success", message),
    info: (message: string) => show("info", message),
  }), [show]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 top-3 z-[100] mx-auto flex w-full max-w-md flex-col gap-2 px-4 sm:top-4">
        {items.map((item) => (
          <ToastRow key={item.id} item={item} onClose={remove} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast() {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error("useToast must be used within ToastProvider");
  return ctx;
}
