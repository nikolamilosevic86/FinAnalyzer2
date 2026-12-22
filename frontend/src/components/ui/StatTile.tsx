/**
 * StatTile — a compact KPI card (label, big value, hint, icon).
 */
import { Card } from "@heroui/react";
import type { ReactNode } from "react";

type Tone = "accent" | "success" | "warning" | "danger" | "default";

const TONE: Record<Tone, string> = {
  accent: "bg-accent-soft text-accent-soft-foreground",
  success: "bg-success-soft text-success-soft-foreground",
  warning: "bg-warning-soft text-warning-soft-foreground",
  danger: "bg-danger-soft text-danger-soft-foreground",
  default: "bg-default text-foreground",
};

interface StatTileProps {
  label: ReactNode;
  value: ReactNode;
  hint?: ReactNode;
  icon?: ReactNode;
  tone?: Tone;
  children?: ReactNode;
  className?: string;
  "data-testid"?: string;
}

export function StatTile({
  label,
  value,
  hint,
  icon,
  tone = "accent",
  children,
  className = "",
  ...rest
}: StatTileProps) {
  return (
    <Card
      className={`border-border/60 gap-2 border p-4 ${className}`}
      data-testid={rest["data-testid"]}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="text-muted text-xs font-medium tracking-wide uppercase">
          {label}
        </div>
        {icon && (
          <span
            className={`grid size-8 place-items-center rounded-lg ${TONE[tone]}`}
          >
            {icon}
          </span>
        )}
      </div>
      <div className="num text-2xl font-semibold tracking-tight">{value}</div>
      {hint && <div className="text-muted text-xs">{hint}</div>}
      {children}
    </Card>
  );
}
