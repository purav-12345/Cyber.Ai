"use client";

import { useCallback, useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";

type Snapshot = {
  id: number;
  created_at: string;
  answered: number;
  score: number;
  change?: number;
  change_within_noise?: boolean;
};
type Change = {
  domain: string;
  name: string;
  before: number;
  after: number;
  change: number;
  within_noise: boolean;
};
type History = {
  snapshots: Snapshot[];
  latest_changes: { score_change?: number; domains?: Change[] };
  min_change: number;
  min_change_domain: number;
};
type Profile = {
  industry: string | null;
  size: string | null;
  share_benchmark: boolean;
  industries: string[];
  sizes: Record<string, string>;
};
type Benchmark = {
  available: boolean;
  reason?: string;
  group?: string;
  peers?: number;
  score?: number;
  peer_mean?: number;
  peer_mean_ci95?: number;
  percentile?: number;
  domains?: {
    domain: string;
    name: string;
    score: number;
    peer_mean: number;
    percentile: number;
  }[];
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

function TrendChart({ points }: { points: Snapshot[] }) {
  const w = 560;
  const h = 180;
  const pad = { l: 32, r: 12, t: 12, b: 24 };
  const x = (i: number) =>
    pad.l +
    (points.length === 1
      ? (w - pad.l - pad.r) / 2
      : (i * (w - pad.l - pad.r)) / (points.length - 1));
  const y = (v: number) => pad.t + ((100 - v) * (h - pad.t - pad.b)) / 100;
  const path = points
    .map((p, i) => `${i ? "L" : "M"}${x(i)},${y(p.score)}`)
    .join(" ");
  return (
    <svg
      viewBox={`0 0 ${w} ${h}`}
      className="w-full max-w-xl"
      role="img"
      aria-label="Overall score at each saved assessment"
    >
      {[0, 50, 100].map((v) => (
        <g key={v}>
          <line
            x1={pad.l}
            x2={w - pad.r}
            y1={y(v)}
            y2={y(v)}
            stroke="#e2e8f0"
            strokeWidth={1}
          />
          <text
            x={pad.l - 6}
            y={y(v) + 4}
            textAnchor="end"
            fontSize={10}
            fill="#64748b"
          >
            {v}
          </text>
        </g>
      ))}
      <path d={path} fill="none" stroke="#2563eb" strokeWidth={2} />
      {points.map((p, i) => (
        <g key={p.id}>
          <circle
            cx={x(i)}
            cy={y(p.score)}
            r={12}
            fill="transparent"
            className="peer"
          >
            <title>
              {`${p.created_at.slice(0, 10)}: ${p.score.toFixed(1)}`}
            </title>
          </circle>
          <circle
            cx={x(i)}
            cy={y(p.score)}
            r={4}
            fill="#2563eb"
            stroke="white"
            strokeWidth={2}
            pointerEvents="none"
          />
        </g>
      ))}
      {points.length > 0 && (
        <text
          x={x(points.length - 1)}
          y={y(points[points.length - 1].score) - 10}
          textAnchor="middle"
          fontSize={11}
          fill="#0f172a"
        >
          {points[points.length - 1].score.toFixed(0)}
        </text>
      )}
    </svg>
  );
}

export default function HistoryPage() {
  const api = useApi();
  const [history, setHistory] = useState<History | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [bench, setBench] = useState<Benchmark | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    Promise.all([
      api.get<History>("/history"),
      api.get<Profile>("/history/profile"),
      api.get<Benchmark>("/history/benchmark"),
    ])
      .then(([h, p, b]) => {
        setHistory(h.data);
        setProfile(p.data);
        setBench(b.data);
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  useEffect(load, [load]);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const { data } = await api.post<{ created: boolean }>(
        "/history/snapshots",
      );
      setMessage(
        data.created
          ? "Assessment saved."
          : "Nothing has changed since the last saved assessment.",
      );
      load();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function saveProfile(next: Partial<Profile>) {
    if (!profile) return;
    const merged = { ...profile, ...next };
    setProfile(merged);
    if (!merged.industry || !merged.size) return;
    try {
      await api.put("/history/profile", {
        industry: merged.industry,
        size: merged.size,
        share_benchmark: merged.share_benchmark,
      });
      load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  const snaps = history?.snapshots ?? [];
  const changes = history?.latest_changes.domains ?? [];

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Progress and benchmarks</h1>
        <UserButton />
      </header>
      <main className="mx-auto max-w-5xl space-y-6 px-6 py-8">
        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </p>
        )}

        <section className="space-y-3 rounded-lg border bg-white p-5">
          <div className="flex items-center justify-between">
            <h2 className="font-medium">Overall score over time</h2>
            <Button onClick={save} disabled={busy}>
              {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              Save this assessment
            </Button>
          </div>
          {message && <p className="text-sm text-slate-600">{message}</p>}
          {snaps.length === 0 ? (
            <p className="text-sm text-slate-600">
              Save an assessment to start tracking progress.
            </p>
          ) : (
            <>
              <TrendChart points={snaps} />
              <table className="text-sm">
                <thead className="text-left text-slate-500">
                  <tr>
                    <th className="pr-6 font-normal">Saved</th>
                    <th className="pr-6 font-normal">Score</th>
                    <th className="font-normal">Change</th>
                  </tr>
                </thead>
                <tbody>
                  {snaps.map((s) => (
                    <tr key={s.id}>
                      <td className="pr-6">{s.created_at.slice(0, 10)}</td>
                      <td className="pr-6">{s.score.toFixed(1)}</td>
                      <td>
                        {s.change === undefined
                          ? "–"
                          : `${s.change > 0 ? "+" : ""}${s.change.toFixed(1)}`}
                        {s.change_within_noise && (
                          <span className="ml-1 text-xs text-slate-500">
                            (within noise)
                          </span>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
          {changes.length > 0 && history && (
            <div>
              <h3 className="mb-1 text-sm font-medium">
                Since the previous assessment
              </h3>
              <ul className="space-y-0.5 text-sm">
                {changes
                  .filter((c) => c.change !== 0)
                  .map((c) => (
                    <li key={c.domain}>
                      {c.name} {c.change > 0 ? "improved" : "declined"} from{" "}
                      {c.before.toFixed(0)} to {c.after.toFixed(0)}
                      {c.within_noise && (
                        <span className="ml-1 text-xs text-slate-500">
                          (within noise)
                        </span>
                      )}
                    </li>
                  ))}
              </ul>
              <p className="mt-2 text-xs text-slate-500">
                Rewording answers and grading errors alone can move the overall
                score by up to {history.min_change} points and one domain by up
                to {history.min_change_domain}, so smaller changes are marked as
                within noise.
              </p>
            </div>
          )}
        </section>

        <section className="space-y-3 rounded-lg border bg-white p-5">
          <h2 className="font-medium">Compared with similar organisations</h2>
          {profile && (
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <select
                aria-label="Industry"
                className="rounded border px-2 py-1"
                value={profile.industry ?? ""}
                onChange={(e) => saveProfile({ industry: e.target.value })}
              >
                <option value="" disabled>
                  Industry
                </option>
                {profile.industries.map((i) => (
                  <option key={i} value={i}>
                    {i}
                  </option>
                ))}
              </select>
              <select
                aria-label="Company size"
                className="rounded border px-2 py-1"
                value={profile.size ?? ""}
                onChange={(e) => saveProfile({ size: e.target.value })}
              >
                <option value="" disabled>
                  Company size
                </option>
                {Object.entries(profile.sizes).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
              <label className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={profile.share_benchmark}
                  onChange={(e) =>
                    saveProfile({ share_benchmark: e.target.checked })
                  }
                />
                Include my anonymised scores in peer averages
              </label>
            </div>
          )}
          {bench && !bench.available && (
            <p className="text-sm text-slate-600">{bench.reason}</p>
          )}
          {bench?.available && bench.domains && (
            <>
              <p className="text-sm text-slate-700">
                Against {bench.peers} organisations ({bench.group}): your score{" "}
                {bench.score?.toFixed(0)}, peer average{" "}
                {bench.peer_mean?.toFixed(0)} ±
                {bench.peer_mean_ci95?.toFixed(0)}. You are ahead of{" "}
                {bench.percentile}% of them.
              </p>
              <div className="flex gap-4 text-xs text-slate-600">
                <span className="flex items-center gap-1">
                  <span className="inline-block h-2 w-4 rounded-sm bg-blue-600" />
                  Your score
                </span>
                <span className="flex items-center gap-1">
                  <span className="inline-block h-3 w-0.5 bg-slate-900" />
                  Peer average
                </span>
              </div>
              <ul className="grid gap-1.5 sm:grid-cols-2">
                {bench.domains.map((d) => (
                  <li
                    key={d.domain}
                    className="flex items-center gap-2"
                    title={`${d.name}: you ${d.score.toFixed(0)}, peers ${d.peer_mean.toFixed(0)} (ahead of ${d.percentile}%)`}
                  >
                    <span className="w-44 shrink-0 text-xs text-slate-600">
                      {d.name}
                    </span>
                    <span className="relative h-3 flex-1 rounded-sm bg-slate-100">
                      <span
                        className="absolute left-0 top-0 h-3 rounded-r bg-blue-600"
                        style={{ width: `${d.score}%` }}
                      />
                      <span
                        className="absolute -top-0.5 h-4 w-0.5 bg-slate-900"
                        style={{ left: `${d.peer_mean}%` }}
                      />
                    </span>
                    <span className="w-14 text-right text-xs">
                      {d.score.toFixed(0)} / {d.peer_mean.toFixed(0)}
                    </span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>
      </main>
    </div>
  );
}
