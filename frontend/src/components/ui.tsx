import { Children, isValidElement } from "react";
import type { ButtonHTMLAttributes, HTMLAttributes, InputHTMLAttributes, OptionHTMLAttributes, ReactElement, ReactNode, SelectHTMLAttributes } from "react";
import { Loader2, SearchX } from "lucide-react";
import { cn, formatMoney } from "@/lib/utils";

export function Button({ className, variant = "primary", size = "md", ...props }: ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "outline" | "danger";
  size?: "sm" | "md" | "lg" | "icon";
}) {
  const variants = {
    primary: "bg-primary text-primary-foreground shadow-sm hover:bg-primary/90",
    secondary: "bg-secondary text-secondary-foreground hover:bg-secondary/75",
    ghost: "text-slate-600 hover:bg-muted hover:text-slate-900",
    outline: "border bg-white text-slate-700 hover:bg-muted",
    danger: "bg-red-600 text-white hover:bg-red-700",
  };
  const sizes = {
    sm: "h-8 rounded-lg px-3 text-xs",
    md: "h-10 rounded-xl px-4 text-sm",
    lg: "h-11 rounded-xl px-5 text-sm",
    icon: "size-10 rounded-xl",
  };
  return (
    <button
      className={cn("inline-flex items-center justify-center gap-2 whitespace-nowrap font-semibold transition disabled:pointer-events-none disabled:opacity-50", variants[variant], sizes[size], className)}
      {...props}
    />
  );
}

export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-2xl border bg-card text-card-foreground shadow-card", className)} {...props} />;
}

export function Badge({ children, tone = "neutral", className }: { children: ReactNode; tone?: "neutral" | "positive" | "negative" | "warning" | "info"; className?: string }) {
  const tones = {
    neutral: "bg-slate-100 text-slate-600",
    positive: "bg-emerald-50 text-emerald-700 ring-emerald-600/10",
    negative: "bg-red-50 text-red-700 ring-red-600/10",
    warning: "bg-amber-50 text-amber-700 ring-amber-600/10",
    info: "bg-sky-50 text-sky-700 ring-sky-600/10",
  };
  return <span className={cn("inline-flex items-center rounded-full px-2.5 py-1 text-[11px] font-semibold ring-1 ring-inset", tones[tone], className)}>{children}</span>;
}

export function Input({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) {
  return <input className={cn("h-10 w-full rounded-xl border bg-white px-3 text-sm text-slate-800 shadow-sm placeholder:text-slate-400 disabled:bg-slate-50", className)} {...props} />;
}

const optionCollator = new Intl.Collator("en", { sensitivity: "base", numeric: true });

function alphabeticalOptions(children: ReactNode) {
  const options = Children.toArray(children);
  if (!options.every((option): option is ReactElement<OptionHTMLAttributes<HTMLOptionElement>> =>
    isValidElement(option) && option.type === "option"
  )) {
    return children;
  }
  return options.sort((a, b) => {
    if (a.props.value === "" || b.props.value === "") {
      return Number(b.props.value === "") - Number(a.props.value === "");
    }
    return optionCollator.compare(
      a.props.label ?? Children.toArray(a.props.children).join(""),
      b.props.label ?? Children.toArray(b.props.children).join(""),
    );
  });
}

export function Select({ className, children, alphabetical = false, ...props }: SelectHTMLAttributes<HTMLSelectElement> & { alphabetical?: boolean }) {
  return <select className={cn("h-10 w-full rounded-xl border bg-white px-3 text-sm text-slate-700 shadow-sm disabled:bg-slate-50", className)} {...props}>{alphabetical ? alphabeticalOptions(children) : children}</select>;
}

export function Progress({ value, className, indicatorClassName }: { value: number; className?: string; indicatorClassName?: string }) {
  const safe = Math.min(100, Math.max(0, Number.isFinite(value) ? value : 0));
  return (
    <div className={cn("h-2 overflow-hidden rounded-full bg-muted", className)} role="progressbar" aria-valuenow={safe} aria-valuemin={0} aria-valuemax={100}>
      <div className={cn("h-full rounded-full bg-primary transition-all", indicatorClassName)} style={{ width: `${safe}%` }} />
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cn("animate-pulse rounded-xl bg-slate-200/70", className)} />;
}

export function LoadingBlock({ label = "Loading" }: { label?: string }) {
  return <div className="flex min-h-44 items-center justify-center text-sm text-muted-foreground"><Loader2 className="mr-2 size-4 animate-spin" />{label}</div>;
}

export function EmptyState({ title, description, action, icon }: { title: string; description: string; action?: ReactNode; icon?: ReactNode }) {
  return (
    <div className="flex min-h-52 flex-col items-center justify-center rounded-2xl border border-dashed bg-white/50 px-6 py-10 text-center">
      <div className="mb-3 flex size-11 items-center justify-center rounded-2xl bg-secondary text-primary">{icon ?? <SearchX className="size-5" />}</div>
      <h3 className="font-display text-base font-bold text-slate-900">{title}</h3>
      <p className="mt-1 max-w-md text-sm leading-6 text-muted-foreground">{description}</p>
      {action ? <div className="mt-4">{action}</div> : null}
    </div>
  );
}

export function Money({ value, currency = "EUR", className }: { value: string | number | null | undefined; currency?: string; className?: string }) {
  return <span className={cn("tabular", className)}>{formatMoney(value, currency)}</span>;
}

export function ErrorNotice({ error, title = "Couldn’t load this view" }: { error: unknown; title?: string }) {
  const message = error instanceof Error ? error.message : "The local API returned an unexpected error.";
  return (
    <div className="rounded-2xl border border-red-200 bg-red-50 p-4 text-sm text-red-800" role="alert">
      <p className="font-semibold">{title}</p>
      <p className="mt-1 text-red-700">{message}</p>
    </div>
  );
}

export function PageHeader({ eyebrow, title, description, actions }: { eyebrow?: string; title: string; description?: string; actions?: ReactNode }) {
  return (
    <header className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
      <div>
        {eyebrow ? <p className="eyebrow mb-1">{eyebrow}</p> : null}
        <h1 className="font-display text-2xl font-extrabold tracking-tight text-slate-950 sm:text-3xl">{title}</h1>
        {description ? <p className="mt-1.5 max-w-2xl text-sm leading-6 text-muted-foreground">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}
