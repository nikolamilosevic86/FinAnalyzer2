/**
 * OnboardingCallout — the 3-step getting-started banner (P6.7, design
 * §4.5). Dismissible; the dismissal persists in localStorage so it
 * shows once per browser.
 */
import { Sparkles, Xmark } from "@gravity-ui/icons";
import { Button, Card } from "@heroui/react";
import { useState } from "react";
import { HELP } from "../../content/help";

const STORAGE_KEY = "finanalyzer2.onboarding-dismissed";

/** Whether the callout was dismissed in this browser. */
function isDismissed(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "1";
  } catch {
    return false;
  }
}

/** The 3-step onboarding callout. */
export function OnboardingCallout() {
  const [dismissed, setDismissed] = useState(isDismissed);

  if (dismissed) return null;

  const dismiss = (): void => {
    try {
      window.localStorage.setItem(STORAGE_KEY, "1");
    } catch {
      // Storage unavailable (private mode): dismiss for this session only.
    }
    setDismissed(true);
  };

  return (
    <section aria-label="Getting started">
      <Card className="border-accent/20 from-accent-soft via-surface to-success-soft/60 relative overflow-hidden border bg-gradient-to-br p-5">
        <div className="flex items-start justify-between gap-4">
          <div className="flex min-w-0 items-start gap-4">
            <span className="bg-accent text-accent-foreground grid size-10 shrink-0 place-items-center rounded-xl shadow-md">
              <Sparkles className="size-5" />
            </span>
            <div className="min-w-0">
              <h2 className="text-base font-semibold tracking-tight">
                Getting started
              </h2>
              <ol className="mt-3 grid gap-3 text-sm md:grid-cols-3">
                <li className="flex gap-3">
                  <span className="bg-surface text-accent grid size-6 shrink-0 place-items-center rounded-full text-xs font-bold shadow-sm">
                    1
                  </span>
                  <span>
                    Press <strong>Refresh all data</strong> on the Dashboard to
                    load the latest numbers, then use the{" "}
                    <strong>ranked list</strong> — sort and filter to build a
                    shortlist.
                  </span>
                </li>
                <li className="flex gap-3">
                  <span className="bg-surface text-accent grid size-6 shrink-0 place-items-center rounded-full text-xs font-bold shadow-sm">
                    2
                  </span>
                  <span>
                    Click a row to open its <strong>company page</strong>:
                    fundamentals, financial statements, score breakdown, and
                    news behind each score.
                  </span>
                </li>
                <li className="flex gap-3">
                  <span className="bg-surface text-accent grid size-6 shrink-0 place-items-center rounded-full text-xs font-bold shadow-sm">
                    3
                  </span>
                  <span>
                    Build a <strong>portfolio</strong> with the optimizer, or{" "}
                    <strong>compare</strong> 2–4 companies side by side.
                  </span>
                </li>
              </ol>
              <p className="text-muted mt-3 text-xs">
                {HELP.onboardingProgressive}
              </p>
              <p className="text-muted mt-1 text-xs">
                All numbers are model estimates based on historical data — not
                financial advice.
              </p>
            </div>
          </div>
          <Button
            isIconOnly
            size="sm"
            variant="ghost"
            onPress={dismiss}
            aria-label="Dismiss getting started"
          >
            <Xmark className="size-4" />
          </Button>
        </div>
      </Card>
    </section>
  );
}
