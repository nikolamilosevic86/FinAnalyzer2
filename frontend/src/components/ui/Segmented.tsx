/**
 * Segmented — a pill-style single-choice button group. Each option is a
 * real button with `aria-pressed` so it stays keyboard and SR friendly.
 */
import type { ReactNode } from "react";

interface SegmentedOption<T extends string> {
  value: T;
  label: ReactNode;
  "aria-label"?: string;
}

interface SegmentedProps<T extends string> {
  value: T;
  options: readonly SegmentedOption<T>[];
  onChange: (value: T) => void;
  "aria-label": string;
  size?: "sm" | "md";
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  size = "sm",
  ...rest
}: SegmentedProps<T>) {
  return (
    <div
      role="group"
      aria-label={rest["aria-label"]}
      className="bg-surface-secondary inline-flex items-center gap-0.5 rounded-full p-1"
    >
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            aria-label={option["aria-label"]}
            onClick={() => onChange(option.value)}
            className={`rounded-full font-medium transition-all outline-none focus-visible:ring-2 focus-visible:ring-[var(--focus)] ${
              size === "sm" ? "px-3 py-1 text-xs" : "px-4 py-1.5 text-sm"
            } ${active ? "bg-surface text-foreground shadow-sm" : "text-muted hover:text-foreground"}`}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}
