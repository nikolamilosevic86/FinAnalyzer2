/**
 * UniverseScopePanel — choose what "Refresh all data", scoring and ML training
 * cover: the common core universe (default) or every screened company.
 */
import { Card, Label, Switch } from "@heroui/react";
import { HELP } from "../../content/help";
import { useUniverseScope } from "../../hooks/useUniverseScope";
import { HowToRead } from "../charts/HowToRead";

const NUMBER = new Intl.NumberFormat("en-US");

/**
 * Scope selector. Renders nothing while the status is loading or unavailable,
 * so it never blocks the dashboard.
 */
export function UniverseScopePanel() {
  const { status, isPending, error, setScope } = useUniverseScope();
  if (status === undefined) return null;

  const isFull = status.scope === "full";
  return (
    <Card
      className="border-border/60 w-full gap-2 border p-4"
      aria-label="Analysis universe"
      role="region"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Switch
          isSelected={isFull}
          isDisabled={isPending}
          onChange={(selected) => setScope(selected ? "full" : "core")}
        >
          <Switch.Content>
            <Switch.Control>
              <Switch.Thumb />
            </Switch.Control>
            <Label>Analyse the full universe</Label>
          </Switch.Content>
        </Switch>
        <HowToRead text={HELP.universeScope} />
      </div>
      <p className="text-muted text-sm">
        {isFull
          ? `Analysing all ${NUMBER.format(status.full_count)} companies — a refresh can take hours.`
          : `Analysing ${NUMBER.format(status.core_count)} companies (S&P 500, Nasdaq-100, Euro Stoxx 50, DAX) out of ${NUMBER.format(status.full_count)} in the full universe.`}
      </p>
      {error && (
        <p role="alert" className="text-danger text-sm">
          {error}
        </p>
      )}
    </Card>
  );
}
