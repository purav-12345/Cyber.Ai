"use client";

import { useCallback, useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Loader2, ThumbsDown, ThumbsUp } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type Product = { product_id: string; name: string; category: string };
type StackItem = {
  product_id: string;
  name: string;
  version: string | null;
  source: string;
};
type Detected = {
  product_id: string;
  name: string;
  versions: string[];
  mentions: number;
  evidence: { document: string; text: string }[];
  in_stack: boolean;
};
type AlertItem = {
  id: number;
  source: "kev" | "nvd" | "advisory";
  item_id: string;
  product: string;
  title: string;
  published: string;
  link: string;
  cvss: number | null;
  kev: boolean;
  kev_due_date: string | null;
  ransomware: boolean;
  matched_by: string;
  action: string | null;
  relevant: boolean | null;
};
type Feed = { alerts: AlertItem[]; stack: StackItem[]; days: number };
type Metrics = {
  alerts_per_week: number;
  kev_alerts_per_week: number;
  marked: number;
  relevance_precision: number | null;
  kev_to_alert_hours_median: number | null;
};

const SOURCE: Record<AlertItem["source"], string> = {
  kev: "Known exploited (CISA KEV)",
  advisory: "Vendor advisory",
  nvd: "New CVE (NVD)",
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

export default function IntelPage() {
  const api = useApi();
  const [catalog, setCatalog] = useState<Product[]>([]);
  const [stack, setStack] = useState<StackItem[]>([]);
  const [detected, setDetected] = useState<Detected[] | null>(null);
  const [feed, setFeed] = useState<Feed | null>(null);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [adding, setAdding] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    Promise.all([
      api.get<Feed>("/intel/feed", { params: { days: 30 } }),
      api.get<Metrics>("/intel/metrics"),
    ])
      .then(([f, m]) => {
        setFeed(f.data);
        setStack(f.data.stack);
        setMetrics(m.data);
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  useEffect(() => {
    api
      .get<Product[]>("/intel/catalog")
      .then(({ data }) => setCatalog(data))
      .catch((e: unknown) => setError(errorText(e)));
    load();
  }, [api, load]);

  async function save(items: StackItem[]) {
    setBusy(true);
    setError(null);
    try {
      const { data } = await api.put<StackItem[]>("/intel/stack", {
        items: items.map((i) => ({
          product_id: i.product_id,
          version: i.version || null,
          source: i.source,
        })),
      });
      setStack(data);
      load();
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function detect() {
    setBusy(true);
    try {
      const { data } = await api.get<Detected[]>("/intel/stack/detect");
      setDetected(data);
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function mark(alert: AlertItem, relevant: boolean) {
    try {
      await api.post(`/intel/alerts/${alert.id}/relevance`, { relevant });
      setFeed(
        (f) =>
          f && {
            ...f,
            alerts: f.alerts.map((a) =>
              a.id === alert.id ? { ...a, relevant } : a,
            ),
          },
      );
    } catch (e: unknown) {
      setError(errorText(e));
    }
  }

  const inStack = new Set(stack.map((s) => s.product_id));

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Threats to your stack</h1>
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

        <section
          aria-labelledby="stack-heading"
          className="space-y-3 rounded-lg border bg-white p-5"
        >
          <div className="flex items-center justify-between">
            <h2 id="stack-heading" className="font-medium">
              Your technology stack
            </h2>
            <Button variant="outline" onClick={detect} disabled={busy}>
              {busy && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
              Find products in my documents
            </Button>
          </div>
          {stack.length === 0 && (
            <p className="text-sm text-slate-600">
              No products yet. Find them in your uploaded documents or add them
              below. Only the products listed here are used to filter alerts.
            </p>
          )}
          <ul className="flex flex-wrap gap-2">
            {stack.map((s) => (
              <li
                key={s.product_id}
                className="flex items-center gap-2 rounded border px-2 py-1 text-sm"
              >
                {s.name}
                <Input
                  aria-label={`${s.name} version`}
                  placeholder="version"
                  className="h-7 w-24"
                  defaultValue={s.version ?? ""}
                  onBlur={(e) => {
                    const version = e.target.value.trim() || null;
                    if (version !== s.version)
                      save(
                        stack.map((x) =>
                          x.product_id === s.product_id ? { ...x, version } : x,
                        ),
                      );
                  }}
                />
                <button
                  aria-label={`Remove ${s.name}`}
                  className="text-slate-500 hover:text-red-600"
                  onClick={() =>
                    save(stack.filter((x) => x.product_id !== s.product_id))
                  }
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
          <div className="flex gap-2">
            <select
              aria-label="Add a product"
              className="rounded border px-2 py-1 text-sm"
              value={adding}
              onChange={(e) => setAdding(e.target.value)}
            >
              <option value="">Add a product…</option>
              {catalog
                .filter((p) => !inStack.has(p.product_id))
                .map((p) => (
                  <option key={p.product_id} value={p.product_id}>
                    {p.name}
                  </option>
                ))}
            </select>
            <Button
              disabled={!adding || busy}
              onClick={() => {
                const p = catalog.find((c) => c.product_id === adding);
                if (p) {
                  save([
                    ...stack,
                    { ...p, version: null, source: "manual" } as StackItem,
                  ]);
                  setAdding("");
                }
              }}
            >
              Add
            </Button>
          </div>
          {detected && (
            <div className="space-y-2 border-t pt-3">
              <h3 className="text-sm font-medium">
                Found in your documents ({detected.length})
              </h3>
              {detected.length === 0 && (
                <p className="text-sm text-slate-600">
                  No known products are named in your documents.
                </p>
              )}
              <ul className="space-y-2">
                {detected.map((d) => (
                  <li key={d.product_id} className="rounded border p-2 text-sm">
                    <div className="flex items-center justify-between">
                      <span>
                        <strong>{d.name}</strong>
                        {d.versions.length > 0 &&
                          ` ${d.versions.join(", ")}`} · {d.mentions} mention
                        {d.mentions === 1 ? "" : "s"}
                      </span>
                      {inStack.has(d.product_id) ? (
                        <span className="text-xs text-emerald-700">
                          in stack
                        </span>
                      ) : (
                        <Button
                          size="sm"
                          variant="outline"
                          disabled={busy}
                          onClick={() =>
                            save([
                              ...stack,
                              {
                                product_id: d.product_id,
                                name: d.name,
                                version:
                                  d.versions.length === 1
                                    ? d.versions[0]
                                    : null,
                                source: "document",
                              },
                            ])
                          }
                        >
                          Confirm
                        </Button>
                      )}
                    </div>
                    {d.evidence[0] && (
                      <p className="mt-1 text-xs text-slate-500">
                        “{d.evidence[0].text}” ({d.evidence[0].document})
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </section>

        {metrics && (
          <dl className="grid gap-3 rounded-lg border bg-white p-5 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-slate-500">Alerts per week</dt>
              <dd className="text-lg font-semibold">
                {metrics.alerts_per_week}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Known exploited per week</dt>
              <dd className="text-lg font-semibold">
                {metrics.kev_alerts_per_week}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Marked relevant</dt>
              <dd className="text-lg font-semibold">
                {metrics.relevance_precision === null
                  ? "–"
                  : `${Math.round(metrics.relevance_precision * 100)}% of ${metrics.marked}`}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">KEV listing to alert</dt>
              <dd className="text-lg font-semibold">
                {metrics.kev_to_alert_hours_median === null
                  ? "–"
                  : `${metrics.kev_to_alert_hours_median} h`}
              </dd>
            </div>
          </dl>
        )}

        <section
          aria-labelledby="alerts-heading"
          className="space-y-3 rounded-lg border bg-white p-5"
        >
          <h2 id="alerts-heading" className="font-medium">
            Alerts (last {feed?.days ?? 30} days)
          </h2>
          {!feed && <Loader2 className="h-5 w-5 animate-spin text-slate-400" />}
          {feed && feed.alerts.length === 0 && (
            <p className="text-sm text-slate-600">
              Nothing affecting your stack.
            </p>
          )}
          <ul className="space-y-2">
            {feed?.alerts.map((a) => (
              <li key={a.id} className="rounded border p-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <span
                    className={`rounded px-1.5 py-0.5 text-xs ${a.kev ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-700"}`}
                  >
                    {SOURCE[a.source]}
                  </span>
                  {a.ransomware && (
                    <span className="rounded bg-red-600 px-1.5 py-0.5 text-xs text-white">
                      ransomware
                    </span>
                  )}
                  <span className="text-slate-500">
                    {a.product} · {a.published}
                    {a.cvss !== null && ` · CVSS ${a.cvss}`}
                    {a.kev_due_date && ` · CISA due ${a.kev_due_date}`}
                  </span>
                </div>
                <a
                  href={a.link}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 block font-medium hover:underline"
                >
                  {a.title}
                </a>
                {a.action && (
                  <p className="text-xs text-slate-600">{a.action}</p>
                )}
                <div className="mt-2 flex items-center gap-2 text-xs text-slate-500">
                  Relevant to you?
                  <button
                    aria-label="Relevant"
                    aria-pressed={a.relevant === true}
                    onClick={() => mark(a, true)}
                    className={
                      a.relevant === true ? "text-emerald-700" : undefined
                    }
                  >
                    <ThumbsUp className="h-4 w-4" />
                  </button>
                  <button
                    aria-label="Not relevant"
                    aria-pressed={a.relevant === false}
                    onClick={() => mark(a, false)}
                    className={
                      a.relevant === false ? "text-red-700" : undefined
                    }
                  >
                    <ThumbsDown className="h-4 w-4" />
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </div>
  );
}
