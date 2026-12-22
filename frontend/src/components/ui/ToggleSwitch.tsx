/**
 * ToggleSwitch — a native checkbox styled like the HeroUI switch, so it
 * keeps native form semantics (role="checkbox") and change events.
 */
import type { ReactNode } from "react";

interface ToggleSwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: ReactNode;
  "aria-label"?: string;
}

export function ToggleSwitch({
  checked,
  onChange,
  label,
  ...rest
}: ToggleSwitchProps) {
  return (
    <label className="text-muted hover:text-foreground inline-flex cursor-pointer items-center gap-2 text-xs font-medium select-none">
      <span className="relative inline-flex">
        <input
          type="checkbox"
          className="peer sr-only"
          checked={checked}
          onChange={(event) => onChange(event.target.checked)}
          aria-label={rest["aria-label"]}
        />
        <span className="bg-default peer-checked:bg-accent h-5 w-9 rounded-full transition-colors peer-focus-visible:ring-2 peer-focus-visible:ring-[var(--focus)]" />
        <span className="bg-white absolute top-0.5 left-0.5 size-4 rounded-full shadow transition-transform peer-checked:translate-x-4" />
      </span>
      {label}
    </label>
  );
}
