"use client";

import { useCallback, useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";

import { useApi } from "@/lib/api";

type Evidence = { sentence: string; similarity: number; label: string };

type DomainCoverage = {
  domain: string;
  score: number;
  is_gap: boolean;
  sentences: number;
  strength: number;
  evidence: Evidence[];
};

type CoverageReport = {
  method: string;
  documents: number;
  gaps: string[];
  domains: DomainCoverage[];
};

const METHODS: { id: string; label: string }[] = [
  { id: "", label: "Recommended" },
  { id: "hybrid", label: "Keywords + meaning" },
  { id: "semantic_graded", label: "Meaning (negation-aware)" },
  { id: "keyword", label: "Keywords only" },
];

function title(domain: string): string {
  return domain
    .split("_")
    .map((w) => (w === "and" ? w : w[0].toUpperCase() + w.slice(1)))
    .join(" ");
}

// Red (gap) through amber to green (well covered); text stays dark for contrast.
function cellColour(d: DomainCoverage): string {
  if (d.is_gap) return d.strength < 0.15 ? "bg-red-200 border-red-300" : "bg-orange-100 border-orange-300";
  return d.strength < 0.75 ? "bg-lime-100 border-lime-300" : "bg-green-200 border-green-300";
}

export default function CoveragePage() {
  const api = useApi();
  const [method, setMethod] = useState("");
  const [report, setReport] = useState<CoverageReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<DomainCoverage | null>(null);

  const load = useCallback(() => {
    setError(null);
    setReport(null);
    api
      .get<CoverageReport>("/coverage", { params: method ? { method } : {} })
      .then(({ data }) => setReport(data))
      .catch((e: unknown) => {
        const detail = isAxiosError(e) ? e.response?.data?.detail : null;
        setError(typeof detail === "string" ? detail : "Could not load coverage. Please try again.");
      });
  }, [api, method]);

  useEffect(load, [load]);

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Policy coverage</h1>
        <UserButton />
      </header>

      <main className="mx-auto max-w-5xl px-6 py-8">
        <p className="mb-4 text-sm text-slate-600">
          How much of each security domain your uploaded policies cover. Statements that say a control is
          <em> not </em>in place count as gaps, not coverage. Select a domain to see the sentences behind its score.
        </p>

        <label className="mb-6 flex items-center gap-2 text-sm">
          Method
          <select
            className="rounded-md border bg-white px-2 py-1"
            value={method}
            onChange={(e) => setMethod(e.target.value)}
          >
            {METHODS.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
        </label>

        {error && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {error}
          </p>
        )}
        {!report && !error && <p className="text-sm text-slate-500">Loading…</p>}

        {report && (
          <>
            <p className="mb-4 text-sm text-slate-700">
              {report.documents} document{report.documents === 1 ? "" : "s"} analysed with <b>{report.method}</b>:{" "}
              {report.gaps.length} of {report.domains.length} domains look like gaps.
            </p>
            <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4" aria-label="Domain coverage heat map">
              {report.domains.map((d) => (
                <li key={d.domain}>
                  <button
                    type="button"
                    onClick={() => setSelected(d)}
                    aria-pressed={selected?.domain === d.domain}
                    className={`h-full w-full rounded-lg border p-3 text-left text-slate-900 ${cellColour(d)}`}
                  >
                    <span className="block text-sm font-medium">{title(d.domain)}</span>
                    <span className="mt-1 block text-xs">
                      {d.is_gap ? "Gap" : "Covered"} · evidence {d.score.toFixed(1)}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            <p className="mt-3 text-xs text-slate-500">
              Red: little or no evidence · orange: weak evidence · light green: covered · green: well covered
            </p>
          </>
        )}

        {selected && (
          <section className="mt-8 rounded-lg border bg-white p-5" aria-live="polite">
            <h2 className="mb-2 font-medium">{title(selected.domain)}</h2>
            {selected.evidence.length === 0 ? (
              <p className="text-sm text-slate-600">No sentence in your documents is about this domain.</p>
            ) : (
              <ul className="space-y-2 text-sm">
                {selected.evidence.map((e, i) => (
                  <li key={i} className="border-l-4 border-slate-200 pl-3">
                    <q>{e.sentence}</q>
                    <span className="ml-2 text-xs text-slate-500">
                      graded {e.label} · similarity {e.similarity.toFixed(2)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
      </main>
    </div>
  );
}
