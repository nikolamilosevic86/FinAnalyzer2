/**
 * SectionCard — the standard HeroUI card chrome for a page panel:
 * icon + title, optional as-of chip, actions slot and HowToRead help.
 */
import { Card, Chip } from "@heroui/react";
import type { ReactNode } from "react";
import { HowToRead } from "../charts/HowToRead";

interface SectionCardProps {
  title: ReactNode;
  icon?: ReactNode | undefined;
  description?: ReactNode | undefined;
  asOf?: string | null | undefined;
  help?: string | undefined;
  actions?: ReactNode | undefined;
  children: ReactNode;
  className?: string | undefined;
  bodyClassName?: string | undefined;
  /** Heading level for the title (defaults to h2). */
  as?: "h2" | "h3";
  "aria-label"?: string | undefined;
  "data-testid"?: string | undefined;
}

export function SectionCard({
  title,
  icon,
  description,
  asOf,
  help,
  actions,
  children,
  className = "",
  bodyClassName = "",
  as: Heading = "h2",
  ...rest
}: SectionCardProps) {
  return (
    <Card
      className={`border-border/60 gap-4 border p-5 shadow-[0_1px_2px_rgb(0_0_0/0.04),0_8px_24px_-12px_rgb(0_0_0/0.08)] ${className}`}
      aria-label={rest["aria-label"]}
      role={rest["aria-label"] ? "region" : undefined}
      data-testid={rest["data-testid"]}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-center gap-3">
          {icon && (
            <span className="bg-accent-soft text-accent-soft-foreground grid size-9 shrink-0 place-items-center rounded-xl">
              {icon}
            </span>
          )}
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <Heading className="text-base font-semibold tracking-tight">
                {title}
              </Heading>
              {asOf && (
                <Chip size="sm" variant="soft" color="default">
                  as of {asOf}
                </Chip>
              )}
            </div>
            {description && (
              <div className="text-muted mt-0.5 text-sm">{description}</div>
            )}
          </div>
        </div>
        <div className="flex items-center gap-1">
          {actions}
          {help && <HowToRead text={help} />}
        </div>
      </div>
      <div className={bodyClassName}>{children}</div>
    </Card>
  );
}
