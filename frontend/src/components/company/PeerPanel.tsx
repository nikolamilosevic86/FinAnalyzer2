/**
 * PeerPanel — same-sector peers with composite scores (P5.4, §4.3 §9).
 *
 * Chips for quick scanning plus a mini-table with score/grade/rank;
 * each peer offers "send to compare" (F17 wiring lands in P5.6).
 */
import { HELP } from "../../content/help";
import { HowToRead } from "../charts/HowToRead";
import { PanelErrorCard } from "../errors/PanelErrorCard";
import { usePeers } from "../../hooks/useCompany";

interface PeerPanelProps {
  ticker: string;
}

export function PeerPanel({ ticker }: PeerPanelProps) {
  const query = usePeers(ticker);

  if (query.isError) {
    return (
      <PanelErrorCard
        message="Could not load peers."
        correlationId=""
        onRetry={() => void query.refetch()}
      />
    );
  }

  const data = query.data;

  return (
    <section aria-label="Sector peers" className="space-y-2">
      <header className="flex items-center gap-2">
        <h3 className="text-medium font-medium">Sector peers</h3>
        <HowToRead text={HELP.peers} />
      </header>

      {query.isLoading ? (
        <div className="h-24 w-full rounded-medium bg-default-100 motion-safe:animate-pulse" />
      ) : !data || data.peers.length === 0 ? (
        <p className="text-small text-default-500">
          No same-sector peers scored in the latest run yet.
        </p>
      ) : (
        <>
          <ul className="flex flex-wrap gap-1" aria-label="Peer tickers">
            {data.peers.map((peer) => (
              <li
                key={peer.ticker}
                className="rounded-small bg-default-100 px-2 py-0.5 text-tiny font-medium text-default-700"
              >
                {peer.ticker}
              </li>
            ))}
          </ul>
          <table className="w-full border-collapse text-small">
            <caption className="sr-only">
              Same-sector peers with their latest composite scores. {HELP.peers}
            </caption>
            <thead>
              <tr className="border-b-1 border-default-200 text-left text-default-600">
                <th scope="col" className="p-2">Ticker</th>
                <th scope="col" className="p-2">Name</th>
                <th scope="col" className="p-2">Score</th>
                <th scope="col" className="p-2">Grade</th>
                <th scope="col" className="p-2">Rank</th>
                <th scope="col" className="p-2">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.peers.map((peer) => (
                <tr key={peer.ticker} className="border-b-1 border-default-100">
                  <td className="p-2 font-medium">{peer.ticker}</td>
                  <td className="p-2">{peer.name}</td>
                  <td className="p-2 tabular-nums">{peer.score.toFixed(1)}</td>
                  <td className="p-2">{peer.grade}</td>
                  <td className="p-2 tabular-nums">#{peer.rank}</td>
                  <td className="p-2 text-right">
                    <button
                      type="button"
                      aria-label={`send ${peer.ticker} to compare`}
                      className="rounded-small border-1 border-default-300 px-2 py-0.5 text-tiny hover:bg-default-100"
                    >
                      Compare
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
