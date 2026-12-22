/**
 * IntrinsicValuePanel — Graham V / MoS with raw inputs (P5.4, §4.3 §3).
 *
 * The explainability contract: V, price, MoS band, and every input
 * (EPS, growth, bond yield) are shown — the mapping is never the only
 * thing visible. Limitations copy is always rendered.
 */
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useIntrinsicValue } from "../../hooks/useCompany";
import { formatCurrency, formatPercent } from "../../lib/format";

interface IntrinsicValuePanelProps {
  ticker: string;
  currency: string;
}

/** The MoS band label for a margin of safety (decimal fraction). */
function mosBand(mos: number): string {
  if (mos >= 0.3) return "Large margin of safety";
  if (mos >= 0) return "Positive margin of safety";
  if (mos >= -0.2) return "Slightly above intrinsic value";
  return "Above estimated intrinsic value";
}

export function IntrinsicValuePanel({ ticker, currency }: IntrinsicValuePanelProps) {
  const query = useIntrinsicValue(ticker);

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load the intrinsic-value estimate."
        correlationId=""
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;

  return (
    <section
      aria-label="Intrinsic value estimate"
      className="rounded-large border-1 border-default-200 bg-content1 p-4"
    >
      <header className="mb-2 flex items-center gap-2">
        <h3 className="text-medium font-medium">Intrinsic value (Graham)</h3>
        <HowToRead text={HELP.intrinsicValue} />
      </header>

      {query.isLoading ? (
        <div className="h-24 w-full rounded-medium bg-default-100 motion-safe:animate-pulse" />
      ) : !data || data.intrinsic_v === null ? (
        <p className="text-small text-default-500">
          {data?.reason ?? "No intrinsic-value estimate available yet."}
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1">
            <p className="text-large font-semibold tabular-nums">
              V = {formatCurrency(data.intrinsic_v, currency)}
            </p>
            {data.price !== null && (
              <p className="text-small text-default-600 tabular-nums">
                price {formatCurrency(data.price, currency)}
              </p>
            )}
            {data.margin_of_safety !== null && (
              <p className="text-small font-medium tabular-nums">
                MoS {formatPercent(data.margin_of_safety)} —{" "}
                {mosBand(data.margin_of_safety)}
              </p>
            )}
          </div>
          {data.inputs && (
            <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-1 text-tiny text-default-600">
              {Object.entries(data.inputs).map(([key, value]) => (
                <div key={key} className="flex gap-1">
                  <dt className="font-medium">{key.replace(/_/g, " ")}:</dt>
                  <dd className="tabular-nums">{value}</dd>
                </div>
              ))}
            </dl>
          )}
          <p className="mt-2 text-tiny text-default-500">
            Limitations: a rule-of-thumb formula on trailing earnings and a
            capped growth assumption — it ignores balance-sheet strength,
            competitive position, and future reinvestment needs. One input
            among several, never a buy/sell threshold.
          </p>
        </>
      )}
    </section>
  );
}
