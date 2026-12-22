/**
 * ModelVotes — per-model ML votes with the disagreement flag (P5.5,
 * design principle 2).
 *
 * Every model's probability + version is shown; when the models
 * disagree (|ΔP| > 0.2) the disagreement is flagged visibly — never
 * averaged away. Hedged copy throughout: model estimates, not advice.
 */
import { TriangleExclamation } from "@gravity-ui/icons";
import { Chip } from "@heroui/react";
import type { ModelVote } from "../../api/company";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { hasDisagreement } from "./modelVoteDisplay";

interface ModelVotesProps {
  votes: ModelVote[];
}

const LABEL_COLOR: Record<string, "success" | "warning" | "danger"> = {
  BUY: "success",
  HOLD: "warning",
  AVOID: "danger",
};

function probColor(p: number): string {
  if (p >= 0.6) return "var(--success)";
  if (p >= 0.4) return "var(--warning)";
  return "var(--danger)";
}

export function ModelVotes({ votes }: ModelVotesProps) {
  const disagreement = hasDisagreement(votes);

  return (
    <div>
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="text-sm font-semibold">Model votes</h4>
        <HowToRead text={HELP.modelVotes} />
        {disagreement && (
          <span
            data-testid="model-disagreement"
            className="bg-warning-soft text-warning-soft-foreground inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold"
          >
            <TriangleExclamation className="size-3" />
            models disagree
          </span>
        )}
      </div>
      {votes.length === 0 ? (
        <p className="text-muted mt-2 text-sm">
          No ML model votes available yet.
        </p>
      ) : (
        <ul className="mt-3 flex flex-col gap-3">
          {votes.map((vote) => (
            <li
              key={vote.model_name}
              className="bg-surface-secondary/60 rounded-xl p-3"
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-sm font-semibold">{vote.model_name}</span>
                {vote.label && (
                  <Chip
                    size="sm"
                    variant="soft"
                    color={LABEL_COLOR[vote.label] ?? "default"}
                  >
                    {vote.label}
                  </Chip>
                )}
              </div>
              <div className="mt-2 flex items-center gap-3">
                <div
                  className="bg-surface-tertiary relative h-2 flex-1 overflow-hidden rounded-full"
                  aria-hidden="true"
                >
                  {vote.probability !== null && (
                    <div
                      className="h-full rounded-full transition-[width] duration-700"
                      style={{
                        width: `${vote.probability * 100}%`,
                        background: probColor(vote.probability),
                      }}
                    />
                  )}
                  <span className="bg-foreground/30 absolute top-0 left-[60%] h-full w-px" />
                </div>
                <span className="text-muted text-xs">
                  P(up ≥10% in 1y){" "}
                  <span className="num text-foreground font-semibold">
                    {vote.probability === null
                      ? "N/A"
                      : vote.probability.toFixed(2)}
                  </span>
                </span>
              </div>
              <span className="text-muted mt-1 block text-[11px]">
                version {vote.model_version}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="text-muted mt-3 text-xs">
        Model estimates from historical patterns — not predictions or advice.
      </p>
    </div>
  );
}
