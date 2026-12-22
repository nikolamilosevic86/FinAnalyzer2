/**
 * HowToRead popover (design §4.5): the shared "How to read this" help
 * affordance. Copy lives in the central help-content module — never
 * inline per-screen strings.
 */
import { CircleQuestion } from "@gravity-ui/icons";
import { Button, Popover } from "@heroui/react";

interface HowToReadProps {
  /** Help copy from the central content module (`content/help.ts`). */
  text: string;
}

/**
 * Small "?" icon button revealing the explanation popover on press.
 */
export function HowToRead({ text }: HowToReadProps) {
  return (
    <Popover>
      <Button
        isIconOnly
        size="sm"
        variant="ghost"
        aria-label="How to read this"
        className="text-muted hover:text-accent size-7 min-w-7"
      >
        <CircleQuestion className="size-4" />
      </Button>
      <Popover.Content placement="bottom end" className="max-w-80">
        <Popover.Dialog>
          <Popover.Arrow />
          <Popover.Heading className="mb-1 text-sm font-semibold">
            How to read this
          </Popover.Heading>
          <p role="note" className="text-muted text-sm leading-relaxed">
            {text}
          </p>
        </Popover.Dialog>
      </Popover.Content>
    </Popover>
  );
}
