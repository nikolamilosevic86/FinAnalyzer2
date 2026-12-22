/**
 * PageHeader — consistent page title block with eyebrow, description and
 * an actions slot.
 */
import type { ReactNode } from "react";

interface PageHeaderProps {
  title: ReactNode;
  eyebrow?: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  help?: ReactNode;
}

export function PageHeader({
  title,
  eyebrow,
  description,
  actions,
  help,
}: PageHeaderProps) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        {eyebrow && (
          <div className="text-accent mb-1 text-xs font-semibold tracking-wider uppercase">
            {eyebrow}
          </div>
        )}
        <div className="flex items-center gap-2">
          <h1 className="text-2xl font-semibold tracking-tight sm:text-3xl">
            {title}
          </h1>
          {help}
        </div>
        {description && (
          <p className="text-muted mt-1.5 max-w-2xl text-sm">{description}</p>
        )}
      </div>
      {actions && (
        <div className="flex flex-wrap items-center gap-2">{actions}</div>
      )}
    </header>
  );
}
