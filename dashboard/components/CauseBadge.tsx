interface CauseBadgeProps {
  category: string;
}

const CATEGORY_STYLES: Record<string, string> = {
  high_memory:
    "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/70 dark:text-rose-200 dark:border-rose-800",
  database_connections:
    "bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/70 dark:text-amber-200 dark:border-amber-800",
  bad_deployment:
    "bg-purple-100 text-purple-800 border-purple-200 dark:bg-purple-950/70 dark:text-purple-200 dark:border-purple-800",
  healthy:
    "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/70 dark:text-emerald-200 dark:border-emerald-800",
};

const NEUTRAL_STYLE =
  "bg-slate-100 text-slate-800 border-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:border-slate-700";

export function CauseBadge({ category }: CauseBadgeProps) {
  const normalized = category.trim().toLowerCase() || "unknown";
  const style = CATEGORY_STYLES[normalized] ?? NEUTRAL_STYLE;
  const label = normalized.replace(/_/g, " ");

  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-semibold capitalize ${style}`}
    >
      {label}
    </span>
  );
}
