/**
 * OnboardingCallout — the 3-step getting-started banner (P6.7, design
 * §4.5). Dismissible; the dismissal persists in localStorage so it
 * shows once per browser.
 */
import { useState } from "react";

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
    <section
      aria-label="Getting started"
      className="rounded-large border-1 border-primary-200 bg-primary-50 p-4 text-small"
    >
      <div className="flex items-start justify-between gap-2">
        <ol className="list-decimal space-y-1 pl-5">
          <li>
            Start with the <strong>ranked list</strong> on the Dashboard — sort and filter to
            build a shortlist.
          </li>
          <li>
            Open a <strong>company page</strong> to read the fundamentals, score breakdown, and
            news behind each score.
          </li>
          <li>
            Build a <strong>portfolio</strong> with the optimizer, or <strong>compare</strong>{" "}
            2–4 companies side by side.
          </li>
        </ol>
        <button
          type="button"
          onClick={dismiss}
          aria-label="Dismiss getting started"
          className="rounded-small border-1 border-default-300 px-2 py-0.5 text-tiny hover:bg-default-100"
        >
          Dismiss
        </button>
      </div>
      <p className="mt-2 text-tiny text-default-500">
        All numbers are model estimates based on historical data — not financial advice.
      </p>
    </section>
  );
}
