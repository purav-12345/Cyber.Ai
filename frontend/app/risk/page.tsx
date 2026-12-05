"use client";

import { useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Loader2, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";

type Summary = {
  expected_annual_loss: number;
  p50: number;
  p90: number;
  p95: number;
  probability_of_any_loss: number;
};
type ScenarioResult = Summary & {
  id: string;
  name: string;
  control_factor: number;
};
type Recommendation = {
  control_id: string;
  eal_reduction: number;
  eal_after: number;
};
type Assessment = {
  total: Summary;
  scenarios: ScenarioResult[];
  recommendations: Recommendation[];
  top_fixes: { controls: string[]; expected_annual_loss_after: number };
  calibrated: boolean;
  simulations: number;
};
type Finding = {
  rank: number;
  cve: string;
  asset: string;
  cvss: number | null;
  epss: number | null;
  epss_percentile: number | null;
  kev: boolean;
  kev_ransomware: boolean;
  kev_due_date: string | null;
  tier: string;
};
type Findings = {
  findings: Finding[];
  counts: {
    total: number;
    kev: number;
    epss_at_least_10pct: number;
    missing_epss: number;
  };
  intel: {
    kev_entries: number;
    epss_scores: number;
    kev_catalog: string | null;
    epss: string;
  };
};

const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

export default function RiskPage() {
  const api = useApi();
  const [assessment, setAssessment] = useState<Assessment | null>(null);
  const [findings, setFindings] = useState<Findings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .post<Assessment>("/risk/assessment", {})
      .then(({ data }) => setAssessment(data))
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  async function upload(file: File) {
    setBusy(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      setFindings(
        (await api.post<Findings>("/risk/findings/upload", form)).data,
      );
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Risk in money and likelihood</h1>
        <UserButton />
      </header>

      <main className="mx-auto max-w-5xl space-y-8 px-6 py-8">
        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </p>
        )}

        <section
          aria-labelledby="loss-heading"
          className="space-y-4 rounded-lg border bg-white p-5"
        >
          <h2 id="loss-heading" className="font-medium">
            Expected annual loss
          </h2>
          {!assessment ? (
            <Loader2
              className="h-5 w-5 animate-spin text-slate-400"
              aria-label="Loading"
            />
          ) : (
            <>
              {!assessment.calibrated && (
                <p className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
                  These figures use illustrative scenario ranges, not your
                  organisation&apos;s. Replace them with your own estimates
                  (POST /risk/assessment with scenarios) before quoting them.
                </p>
              )}
              <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                <div>
                  <dt className="text-xs text-slate-500">Expected per year</dt>
                  <dd className="text-2xl font-semibold">
                    {money.format(assessment.total.expected_annual_loss)}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">
                    1-in-10 bad year (P90)
                  </dt>
                  <dd className="text-2xl font-semibold">
                    {money.format(assessment.total.p90)}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">Chance of any loss</dt>
                  <dd className="text-2xl font-semibold">
                    {(assessment.total.probability_of_any_loss * 100).toFixed(
                      0,
                    )}
                    %
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">
                    After top {assessment.top_fixes.controls.length} fixes
                  </dt>
                  <dd className="text-2xl font-semibold text-emerald-700">
                    {money.format(
                      assessment.top_fixes.expected_annual_loss_after,
                    )}
                  </dd>
                </div>
              </dl>

              <h3 className="pt-2 text-sm font-medium">
                Fixes that cut expected loss most
              </h3>
              <ol className="space-y-1 text-sm">
                {assessment.recommendations.slice(0, 8).map((r) => (
                  <li
                    key={r.control_id}
                    className="flex justify-between border-b py-1"
                  >
                    <span className="font-mono">{r.control_id}</span>
                    <span>&minus;{money.format(r.eal_reduction)} / year</span>
                  </li>
                ))}
              </ol>

              <h3 className="pt-2 text-sm font-medium">By scenario</h3>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr>
                    <th className="py-1">Scenario</th>
                    <th className="py-1 text-right">Expected / year</th>
                    <th className="py-1 text-right">P90</th>
                    <th className="py-1 text-right">
                      Controls reduce likelihood to
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {assessment.scenarios.map((s) => (
                    <tr key={s.id} className="border-t">
                      <td className="py-1">{s.name}</td>
                      <td className="py-1 text-right">
                        {money.format(s.expected_annual_loss)}
                      </td>
                      <td className="py-1 text-right">{money.format(s.p90)}</td>
                      <td className="py-1 text-right">
                        {(s.control_factor * 100).toFixed(0)}%
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>

        <section
          aria-labelledby="cve-heading"
          className="space-y-4 rounded-lg border bg-white p-5"
        >
          <h2 id="cve-heading" className="font-medium">
            Which vulnerabilities to fix first
          </h2>
          <p className="text-sm text-slate-600">
            Upload a scanner export (CSV with a <code>cve</code> column,
            optionally <code>asset</code> and <code>cvss</code>). Findings are
            ranked by evidence of exploitation: on CISA&apos;s Known Exploited
            Vulnerabilities list first, then by FIRST EPSS probability of
            exploitation, then by CVSS severity.
          </p>
          <label className="inline-flex cursor-pointer items-center gap-2">
            <input
              type="file"
              accept=".csv,text/csv"
              className="sr-only"
              onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])}
              disabled={busy}
            />
            <Button asChild variant="outline" disabled={busy}>
              <span>
                {busy ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <Upload className="mr-2 h-4 w-4" />
                )}
                Upload findings CSV
              </span>
            </Button>
          </label>
          {findings && (
            <>
              <p className="text-sm text-slate-600">
                {findings.counts.total} findings: {findings.counts.kev} known
                exploited, {findings.counts.epss_at_least_10pct} with EPSS &ge;
                10%. KEV catalog {findings.intel.kev_catalog ?? "not loaded"}.
              </p>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr>
                    <th className="py-1">#</th>
                    <th className="py-1">CVE</th>
                    <th className="py-1">Asset</th>
                    <th className="py-1 text-right">CVSS</th>
                    <th className="py-1 text-right">EPSS</th>
                    <th className="py-1">Priority</th>
                  </tr>
                </thead>
                <tbody>
                  {findings.findings.slice(0, 200).map((f) => (
                    <tr
                      key={`${f.cve}-${f.asset}-${f.rank}`}
                      className="border-t"
                    >
                      <td className="py-1">{f.rank}</td>
                      <td className="py-1 font-mono">
                        <a
                          className="underline"
                          href={`https://nvd.nist.gov/vuln/detail/${f.cve}`}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {f.cve}
                        </a>
                      </td>
                      <td className="py-1">{f.asset}</td>
                      <td className="py-1 text-right">{f.cvss ?? "–"}</td>
                      <td className="py-1 text-right">
                        {f.epss === null
                          ? "–"
                          : `${(f.epss * 100).toFixed(1)}%`}
                      </td>
                      <td className="py-1">
                        {f.tier}
                        {f.kev_ransomware && " (used by ransomware)"}
                        {f.kev_due_date && `, CISA due ${f.kev_due_date}`}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </section>
      </main>
    </div>
  );
}
