/**
 * IntrinsicValuePanel — Graham V / MoS with raw inputs (P5.4, §4.3 §3).
 *
 * The explainability contract: V, price, MoS band, and every input
 * (EPS, growth, bond yield) are shown — the mapping is never the only
 * thing visible. Limitations copy is always rendered.
 */
import { CircleInfo, ScalesBalanced } from "@gravity-ui/icons";
import { Chip, Skeleton } from "@heroui/react";
import { HELP } from "../../content/help";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { useIntrinsicValue } from "../../hooks/useCompany";
import { formatCurrency, formatPercent } from "../../lib/format";
import { EmptyState } from "../ui/EmptyState";
import { SectionCard } from "../ui/SectionCard";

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

function mosColor(mos: number): "success" | "accent" | "warning" | "danger" {
  if (mos >= 0.3) return "success";
  if (mos >= 0) return "accent";
  if (mos >= -0.2) return "warning";
  return "danger";
}

/** Price-vs-V gauge: where today's price sits relative to intrinsic value. */
function ValueGauge({ value, price }: { value: number; price: number }) {
  const max = Math.max(value, price) * 1.25;
  const vPos = (value / max) * 100;
  const pPos = (price / max) * 100;
  const cheap = price <= value;
  return (
    <div className="mt-5 mb-2" aria-hidden="true">
      <div className="bg-surface-tertiary relative h-3 rounded-full">
        <div
          className="absolute top-0 h-full rounded-full"
          style={{
            left: `${Math.min(vPos, pPos)}%`,
            width: `${Math.abs(vPos - pPos)}%`,
            background: cheap
              ? "linear-gradient(90deg, var(--success), color-mix(in oklch, var(--success) 40%, transparent))"
              : "linear-gradient(90deg, color-mix(in oklch, var(--danger) 40%, transparent), var(--danger))",
          }}
        />
        <div
          className="absolute -top-1.5 flex -translate-x-1/2 flex-col items-center"
          style={{ left: `${vPos}%` }}
        >
          <span className="bg-accent ring-surface size-6 rounded-full ring-4" />
          <span className="text-accent mt-1 text-[10px] font-bold uppercase">
            V
          </span>
        </div>
        <div
          className="absolute -top-1.5 flex -translate-x-1/2 flex-col items-center"
          style={{ left: `${pPos}%` }}
        >
          <span className="bg-foreground ring-surface size-6 rounded-full ring-4" />
          <span className="mt-1 text-[10px] font-bold uppercase">Price</span>
        </div>
      </div>
      <div className="h-5" />
    </div>
  );
}

const INPUT_LABELS: Record<string, string> = {
  eps: "eps",
  growth_g: "growth g",
  bond_yield_y: "bond yield y",
};

export function IntrinsicValuePanel({
  ticker,
  currency,
}: IntrinsicValuePanelProps) {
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
    <section aria-label="Intrinsic value estimate" className="h-full">
      <SectionCard
        title="Intrinsic value (Graham)"
        as="h3"
        icon={<ScalesBalanced className="size-4.5" />}
        asOf={data?.as_of ?? null}
        help={HELP.intrinsicValue}
        className="h-full"
      >
        {query.isLoading ? (
          <Skeleton className="h-32 w-full rounded-2xl" />
        ) : !data || data.intrinsic_v == null ? (
          <EmptyState height={160} icon={<ScalesBalanced className="size-5" />}>
            {data?.reason ?? "No intrinsic-value estimate available yet."}
          </EmptyState>
        ) : (
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-end justify-between gap-3">
              <div>
                <p className="num text-3xl font-semibold tracking-tight">
                  V = {formatCurrency(data.intrinsic_v, currency)}
                </p>
                {data.price !== null && (
                  <p className="text-muted num mt-0.5 text-sm">
                    price {formatCurrency(data.price, currency)}
                  </p>
                )}
              </div>
              {data.margin_of_safety !== null && (
                <Chip
                  size="lg"
                  variant="soft"
                  color={mosColor(data.margin_of_safety)}
                >
                  <span className="num font-semibold">
                    MoS {formatPercent(data.margin_of_safety)} —{" "}
                    {mosBand(data.margin_of_safety)}
                  </span>
                </Chip>
              )}
            </div>

            {data.price !== null && data.price > 0 && data.intrinsic_v > 0 && (
              <ValueGauge value={data.intrinsic_v} price={data.price} />
            )}

            {data.inputs && (
              <dl className="grid grid-cols-3 gap-2">
                {Object.entries(data.inputs).map(([key, value]) => (
                  <div
                    key={key}
                    className="bg-surface-secondary rounded-xl px-3 py-2"
                  >
                    <dt className="text-muted text-[11px] font-medium tracking-wide uppercase">
                      {INPUT_LABELS[key] ?? key.replace(/_/g, " ")}:
                    </dt>
                    <dd className="num text-sm font-semibold">{value}</dd>
                  </div>
                ))}
              </dl>
            )}
            <p className="text-muted flex gap-2 text-xs leading-relaxed">
              <CircleInfo className="mt-0.5 size-3.5 shrink-0" />
              <span>
                Limitations: a rule-of-thumb formula on trailing earnings and a
                capped growth assumption — it ignores balance-sheet strength,
                competitive position, and future reinvestment needs. One input
                among several, never a buy/sell threshold.
              </span>
            </p>
          </div>
        )}
      </SectionCard>
    </section>
  );
}
