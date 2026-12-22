/**
 * HowToRead popover (design §4.5): the shared "How to read this" help
 * affordance. Copy lives in the central help-content module — never
 * inline per-screen strings.
 */
import { useState } from "react";

interface HowToReadProps {
  /** Help copy from the central content module (`content/help.ts`). */
  text: string;
}

/**
 * Small "?" button revealing the explanation popover on click.
 */
export function HowToRead({ text }: HowToReadProps) {
  const [open, setOpen] = useState(false);
  return (
    <span className="relative inline-flex">
      <button
        type="button"
        aria-label="How to read this"
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="flex h-5 w-5 items-center justify-center rounded-full border-1 border-default-400 text-tiny text-default-500 hover:bg-default-100"
      >
        ?
      </button>
      {open && (
        <span
          role="note"
          className="absolute right-0 top-6 z-20 w-64 rounded-medium border-1 border-default-200 bg-content1 p-3 text-tiny text-default-700 shadow-medium"
        >
          {text}
        </span>
      )}
    </span>
  );
}
