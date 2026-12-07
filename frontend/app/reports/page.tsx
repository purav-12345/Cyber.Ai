"use client";

import { useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Download, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type Domain = { domain: string; name: string; score: number };
type Action = {
  rank: number;
  control_id: string;
  action: string;
  hours: number;
  score_gain: number;
};
type Summary = {
  grade: string;
  score: number;
  answered: number;
  controls: number;
  domains: Domain[];
  frameworks: { framework: string; name: string; readiness: number }[];
  risk: {
    expected_annual_loss: number;
    p90: number;
    after_top_fixes: number;
    note: string;
  };
  actions: Action[];
  exposure: { exposed: number };
};
type Metrics = {
  reports: number;
  seconds_p95: number | null;
  ratings: number;
  nps: number | null;
};

const FORMATS = [
  { fmt: "pdf", label: "PDF" },
  { fmt: "docx", label: "Word" },
  { fmt: "xlsx", label: "Excel" },
];
const GRADE_COLOUR: Record<string, string> = {
  A: "text-emerald-600",
  B: "text-emerald-600",
  C: "text-amber-600",
  D: "text-orange-600",
  F: "text-red-600",
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

function money(x: number): string {
  return x >= 1e6 ? `$${(x / 1e6).toFixed(2)}M` : `$${Math.round(x / 1e3)}k`;
}

export default function ReportsPage() {
  const api = useApi();
  const [org, setOrg] = useState("");
  const [summary, setSummary] = useState<Summary | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [rated, setRated] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([
      api.get<Summary>("/reports/summary"),
      api.get<Metrics>("/reports/metrics"),
    ])
      .then(([s, m]) => {
        setSummary(s.data);
        setMetrics(m.data);
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  async function download(fmt: string) {
    setBusy(fmt);
    setError(null);
    try {
      const { data } = await api.get<Blob>(`/reports/download/${fmt}`, {
        params: { organisation: org.trim() || undefined },
        responseType: "blob",
      });
      const url = URL.createObjectURL(data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `cyberai-assessment.${fmt}`;
      a.click();
      URL.revokeObjectURL(url);
      const m = await api.get<Metrics>("/reports/metrics");
      setMetrics(m.data);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function rate(score: number) {
    try {
      await api.post("/reports/feedback", { score });
      setRated(true);
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Reports</h1>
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
          <h2 className="font-medium">Download</h2>
          <p className="text-sm text-slate-600">
            An executive summary (grade, scores by domain, expected loss and the
            top five actions) followed by a technical appendix with the evidence
            for each control, cited from your uploaded documents.
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <Input
              className="max-w-xs"
              placeholder="Organisation name (optional)"
              aria-label="Organisation name"
              maxLength={100}
              value={org}
              onChange={(e) => setOrg(e.target.value)}
            />
            {FORMATS.map(({ fmt, label }) => (
              <Button
                key={fmt}
                onClick={() => download(fmt)}
                disabled={busy !== null}
              >
                {busy === fmt ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <Download className="mr-2 h-4 w-4" />
                )}
                {label}
              </Button>
            ))}
          </div>
          {metrics && metrics.reports > 0 && (
            <p className="text-xs text-slate-500">
              {metrics.reports} reports generated
              {metrics.seconds_p95 !== null &&
                `, 95% in under ${metrics.seconds_p95.toFixed(1)} s`}
              {metrics.nps !== null &&
                ` · NPS ${metrics.nps} from ${metrics.ratings} ratings`}
            </p>
          )}
        </section>

        {summary && (
          <section className="space-y-5 rounded-lg border bg-white p-5">
            <div className="flex items-center gap-6">
              <span
                className={`text-6xl font-bold ${GRADE_COLOUR[summary.grade]}`}
                aria-label={`Grade ${summary.grade}`}
              >
                {summary.grade}
              </span>
              <p className="text-sm text-slate-700">
                Overall score {Math.round(summary.score)}/100 (
                {summary.answered} of {summary.controls} controls answered).
                Expected annual loss {money(summary.risk.expected_annual_loss)};
                one year in ten, more than {money(summary.risk.p90)}.{" "}
                {summary.exposure.exposed} ATT&amp;CK techniques are left
                exposed.
              </p>
            </div>

            <div>
              <h3 className="mb-2 text-sm font-medium">Score by domain</h3>
              <ul className="grid gap-1 sm:grid-cols-2">
                {summary.domains.map((d) => (
                  <li key={d.domain} className="flex items-center gap-2">
                    <span className="w-48 shrink-0 text-xs text-slate-600">
                      {d.name}
                    </span>
                    <span className="h-2 flex-1 rounded bg-slate-100">
                      <span
                        className="block h-2 rounded bg-blue-600"
                        style={{ width: `${d.score}%` }}
                      />
                    </span>
                    <span className="w-8 text-right text-xs">
                      {Math.round(d.score)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>

            <div>
              <h3 className="mb-2 text-sm font-medium">Top actions</h3>
              <ol className="space-y-1 text-sm">
                {summary.actions.map((a) => (
                  <li key={a.control_id}>
                    <span className="font-mono text-xs text-slate-500">
                      {a.control_id}
                    </span>{" "}
                    {a.action}{" "}
                    <span className="text-xs text-slate-500">
                      ({Math.round(a.hours)} h, +{a.score_gain.toFixed(1)}{" "}
                      points)
                    </span>
                  </li>
                ))}
              </ol>
            </div>
            <p className="text-xs italic text-slate-500">{summary.risk.note}</p>
          </section>
        )}

        <section className="rounded-lg border bg-white p-5">
          <h2 className="mb-2 text-sm font-medium">
            How likely are you to recommend this report to a colleague?
          </h2>
          {rated ? (
            <p className="text-sm text-slate-600">Thank you.</p>
          ) : (
            <div className="flex flex-wrap gap-1">
              {Array.from({ length: 11 }, (_, i) => (
                <button
                  key={i}
                  onClick={() => rate(i)}
                  className="h-8 w-8 rounded border text-sm hover:bg-slate-100"
                >
                  {i}
                </button>
              ))}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
