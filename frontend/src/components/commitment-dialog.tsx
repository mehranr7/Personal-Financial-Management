import { X } from "lucide-react";
import { useId, useLayoutEffect, useRef } from "react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui";

export function CommitmentDialog({ title, description, onClose, children }: {
  title: string;
  description?: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const descriptionId = useId();

  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    dialog.showModal();
    return () => dialog.close();
  }, []);

  return <dialog ref={ref} aria-labelledby={titleId} aria-describedby={description ? descriptionId : undefined}
    className="fixed inset-0 m-auto max-h-[76dvh] w-[calc(100%_-_2rem)] max-w-lg overflow-hidden rounded-xl border bg-white p-0 text-slate-900 shadow-xl backdrop:bg-slate-950/45"
    onCancel={(event) => { event.preventDefault(); onClose(); }}
    onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}>
    <div className="flex max-h-[76dvh] flex-col">
      <header className="flex shrink-0 items-start justify-between gap-3 border-b px-4 py-3">
        <div className="min-w-0">
          <h2 id={titleId} className="break-words text-base font-semibold">{title}</h2>
          {description && <p id={descriptionId} className="mt-1 text-xs text-muted-foreground">{description}</p>}
        </div>
        <Button type="button" variant="ghost" size="icon" className="size-8 shrink-0" onClick={onClose} aria-label="Close dialog">
          <X className="size-4" />
        </Button>
      </header>
      <div className="min-h-0 overflow-y-auto overscroll-contain px-4 py-3">{children}</div>
    </div>
  </dialog>;
}
