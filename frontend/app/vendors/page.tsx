"use client";

import { useCallback, useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Copy, Loader2, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type VendorRow = {
  id: number;
  name: string;
  criticality: "low" | "medium" | "high";
  latest_status: string | null;
  score: number | null;
  risk: "low" | "medium" | "high" | null;
  assessed_at: string | null;
};
type Response = {
  control_id: string;
  question: string;
  source_question: string | null;
  answer: string;
  label: string;
  graded_label: string;
  confidence: number;
  auto: boolean;
  reviewed: boolean;
};
type Assessment = {
  id: number;
  questionnaire: string;
  status: string;
  sent_at: string;
  submitted_at: string | null;
  needs_review: number;
  score: number | null;
  responses: Response[];
};
type Detail = {
  id: number;
  name: string;
  criticality: string;
  risk: string | null;
  score: number | null;
  assessments: Assessment[];
};
type Metrics = {
  vendors: number;
  vendors_assessed: number;
  turnaround_days_median: number | null;
  graded_automatically: number | null;
  reviewer_overrides: number;
};

const RISK: Record<string, string> = {
  high: "bg-red-100 text-red-800",
  medium: "bg-amber-100 text-amber-800",
  low: "bg-emerald-100 text-emerald-800",
};
const LABELS = ["yes", "partial", "no", "unknown"];

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

function pct(x: number | null): string {
  return x === null ? "–" : `${Math.round(x * 100)}%`;
}

export default function VendorsPage() {
  const api = useApi();
  const [rows, setRows] = useState<VendorRow[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [name, setName] = useState("");
  const [criticality, setCriticality] = useState("medium");
  const [kind, setKind] = useState("lite");
  const [link, setLink] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    Promise.all([
      api.get<VendorRow[]>("/vendors"),
      api.get<Metrics>("/vendors/metrics"),
    ])
      .then(([v, m]) => {
        setRows(v.data);
        setMetrics(m.data);
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  useEffect(load, [load]);

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function open(id: number) {
    setLink(null);
    const res = await run(() => api.get<Detail>(`/vendors/${id}`));
    if (res) setDetail(res.data);
  }

  async function add() {
    await run(() => api.post("/vendors", { name, criticality }));
    setName("");
    load();
  }

  async function send() {
    if (!detail) return;
    const res = await run(() =>
      api.post<{ path: string }>(`/vendors/${detail.id}/assessments`, {
        questionnaire: kind,
      }),
    );
    if (res) {
      setLink(`${window.location.origin}${res.data.path}`);
      open(detail.id);
      load();
    }
  }

  async function importFile(file: File) {
    if (!detail) return;
    const form = new FormData();
    form.append("file", file);
    await run(() => api.post(`/vendors/${detail.id}/import`, form));
    open(detail.id);
    load();
  }

  async function review(a: Assessment, r: Response, label: string) {
    await run(() =>
      api.post(`/vendors/assessments/${a.id}/answers/${r.control_id}/review`, {
        label,
      }),
    );
    if (detail) open(detail.id);
    load();
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Vendor risk</h1>
        <UserButton />
      </header>
      <main className="mx-auto max-w-6xl space-y-6 px-6 py-8">
        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </p>
        )}
        {metrics && (
          <dl className="grid gap-3 rounded-lg border bg-white p-5 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-slate-500">Vendors assessed</dt>
              <dd className="text-lg font-semibold">
                {metrics.vendors_assessed} of {metrics.vendors}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Median turnaround</dt>
              <dd className="text-lg font-semibold">
                {metrics.turnaround_days_median === null
                  ? "–"
                  : `${metrics.turnaround_days_median} days`}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Graded automatically</dt>
              <dd className="text-lg font-semibold">
                {pct(metrics.graded_automatically)}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Reviewer overrides</dt>
              <dd className="text-lg font-semibold">
                {metrics.reviewer_overrides}
              </dd>
            </div>
          </dl>
        )}

        <div className="grid gap-6 md:grid-cols-[2fr_3fr]">
          <section className="space-y-3 rounded-lg border bg-white p-5">
            <h2 className="font-medium">Vendors</h2>
            <div className="flex gap-2">
              <Input
                placeholder="Vendor name"
                aria-label="Vendor name"
                maxLength={200}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
              <select
                aria-label="Criticality"
                className="rounded border px-2 text-sm"
                value={criticality}
                onChange={(e) => setCriticality(e.target.value)}
              >
                <option value="low">Low criticality</option>
                <option value="medium">Medium criticality</option>
                <option value="high">High criticality</option>
              </select>
              <Button onClick={add} disabled={!name.trim() || busy}>
                Add
              </Button>
            </div>
            <ul className="divide-y">
              {rows.map((v) => (
                <li key={v.id}>
                  <button
                    className={`flex w-full items-center justify-between px-1 py-2 text-left text-sm hover:bg-slate-50 ${detail?.id === v.id ? "bg-slate-50" : ""}`}
                    onClick={() => open(v.id)}
                  >
                    <span>
                      {v.name}
                      <span className="ml-2 text-xs text-slate-500">
                        {v.criticality} criticality ·{" "}
                        {v.latest_status ?? "not assessed"}
                      </span>
                    </span>
                    {v.risk && (
                      <span
                        className={`rounded px-1.5 py-0.5 text-xs ${RISK[v.risk]}`}
                      >
                        {v.risk} risk · {pct(v.score)}
                      </span>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          </section>

          <section className="space-y-4 rounded-lg border bg-white p-5">
            {!detail && (
              <p className="text-sm text-slate-600">
                Select a vendor to send a questionnaire, import one they have
                completed, or review its answers.
              </p>
            )}
            {detail && (
              <>
                <h2 className="font-medium">
                  {detail.name}{" "}
                  {detail.risk && (
                    <span
                      className={`ml-2 rounded px-1.5 py-0.5 text-xs ${RISK[detail.risk]}`}
                    >
                      {detail.risk} risk
                    </span>
                  )}
                </h2>
                <div className="flex flex-wrap items-center gap-2">
                  <select
                    aria-label="Questionnaire"
                    className="rounded border px-2 py-1 text-sm"
                    value={kind}
                    onChange={(e) => setKind(e.target.value)}
                  >
                    <option value="lite">Lite (12 questions)</option>
                    <option value="full">Full (48 questions)</option>
                  </select>
                  <Button onClick={send} disabled={busy}>
                    {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                    Create questionnaire link
                  </Button>
                  <label className="inline-flex cursor-pointer items-center gap-1 rounded border px-3 py-1.5 text-sm">
                    <Upload className="h-4 w-4" /> Import completed SIG / CAIQ
                    <input
                      type="file"
                      accept=".csv,.xlsx"
                      className="hidden"
                      onChange={(e) =>
                        e.target.files?.[0] && importFile(e.target.files[0])
                      }
                    />
                  </label>
                </div>
                {link && (
                  <div className="flex items-center gap-2 rounded border border-amber-200 bg-amber-50 p-2 text-xs">
                    <span className="break-all font-mono">{link}</span>
                    <button
                      aria-label="Copy link"
                      onClick={() => navigator.clipboard.writeText(link)}
                    >
                      <Copy className="h-4 w-4" />
                    </button>
                    <span className="text-amber-800">
                      Shown once. Send it to the vendor.
                    </span>
                  </div>
                )}
                {detail.assessments.map((a) => (
                  <div key={a.id} className="space-y-2 border-t pt-3">
                    <p className="text-sm">
                      <strong>{a.questionnaire}</strong> · {a.status} · sent{" "}
                      {a.sent_at.slice(0, 10)}
                      {a.score !== null && ` · ${pct(a.score)} in place`}
                      {a.needs_review > 0 && ` · ${a.needs_review} to review`}
                    </p>
                    <ul className="space-y-2">
                      {a.responses.map((r) => (
                        <li
                          key={r.control_id}
                          className={`rounded border p-2 text-xs ${!r.auto && !r.reviewed ? "border-amber-300" : ""}`}
                        >
                          <p className="font-medium">
                            {r.control_id}: {r.question}
                          </p>
                          {r.source_question && (
                            <p className="text-slate-500">
                              Vendor&apos;s question: {r.source_question}
                            </p>
                          )}
                          <p className="mt-1 text-slate-700">{r.answer}</p>
                          <div className="mt-1 flex items-center gap-2">
                            <select
                              aria-label={`Grade for ${r.control_id}`}
                              className="rounded border px-1"
                              value={r.label}
                              onChange={(e) => review(a, r, e.target.value)}
                            >
                              {LABELS.map((l) => (
                                <option key={l}>{l}</option>
                              ))}
                            </select>
                            <span className="text-slate-500">
                              {r.reviewed
                                ? `reviewed (graded ${r.graded_label})`
                                : r.auto
                                  ? `graded automatically (${Math.round(r.confidence * 100)}% confidence)`
                                  : "needs review"}
                            </span>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                ))}
              </>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
