/**
 * ModelVotes — per-model ML votes with the disagreement flag (P5.5,
 * design principle 2).
 *
 * Every model's probability + version is shown; when the models
 * disagree (|ΔP| > 0.2) the disagreement is flagged visibly — never
 * averaged away. Hedged copy throughout: model estimates, not advice.
 */
import type { ModelVote } from "../../api/company";
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { hasDisagreement } from "./modelVoteDisplay";

interface ModelVotesProps {
  votes: ModelVote[];
}

export function ModelVotes({ votes }: ModelVotesProps) {
  const disagreement = hasDisagreement(votes);

  return (
    <div>
      <div className="flex items-center gap-2">
        <h4 className="text-small font-medium">Model votes</h4>
        <HowToRead text={HELP.modelVotes} />
        {disagreement && (
          <span
            data-testid="model-disagreement"
            className="rounded-small bg-warning-100 px-1.5 py-0.5 text-tiny font-medium text-warning-700"
          >
            models disagree
          </span>
        )}
      </div>
      {votes.length === 0 ? (
        <p className="text-small text-default-500">No ML model votes available yet.</p>
      ) : (
        <ul className="mt-1 space-y-1">
          {votes.map((vote) => (
            <li key={vote.model_name} className="text-small">
              <span className="font-medium">{vote.model_name}</span>
              <span className="text-default-600">
                {" "}
                · P(up ≥10% in 1y){" "}
                <span className="tabular-nums">
                  {vote.probability === null ? "N/A" : vote.probability.toFixed(2)}
                </span>
                {vote.label && ` · ${vote.label}`}
              </span>
              <span className="block text-tiny text-default-500">
                version {vote.model_version}
              </span>
            </li>
          ))}
        </ul>
      )}
      <p className="mt-1 text-tiny text-default-500">
        Model estimates from historical patterns — not predictions or advice.
      </p>
    </div>
  );
}
