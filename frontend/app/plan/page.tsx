"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Download, Github, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type RankBy = "balanced" | "score" | "risk";
type Action = {
  rank: number;
  control_id: string;
  domain: string;
  title: string;
  action: string;
  current: string;
  effort: "low" | "medium" | "high";
  kind: string;
  hours: number;
  score_gain: number;
  eal_reduction: number;
  techniques_closed: number;
  category: string;
  projected_score: number;
  cumulative_hours: number;
};
type Plan = {
  score: number;
  max_score: number;
  actions: Action[];
  quick_wins: string[];
  effort_note: string;
};
type Simulation = {
  score_before: number;
  score_after: number;
  expected_annual_loss_before: number;
  expected_annual_loss_after: number;
  exposed_techniques_before: number;
  exposed_techniques_after: number;
  hours: number;
  frameworks: { framework: string; name: string; readiness: number }[];
};
type Issue = {
  control_id: string;
  title: string;
  body: string;
  labels: string[];
};

const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});
const categoryStyle: Record<string, string> = {
  "quick win": "bg-emerald-100 text-emerald-800",
  "major project": "bg-sky-100 text-sky-800",
  "fill-in": "bg-slate-100 text-slate-700",
  deprioritise: "bg-amber-50 text-amber-800",
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

export default function PlanPage() {
  const api = useApi();
  const [rankBy, setRankBy] = useState<RankBy>("balanced");
  const [plan, setPlan] = useState<Plan | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [sim, setSim] = useState<Simulation | null>(null);
  const [repo, setRepo] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<Plan>("/plan", { params: { rank_by: rankBy } })
      .then(({ data }) => {
        setPlan(data);
        setSelected(new Set(data.quick_wins));
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api, rankBy]);

  const simulate = useCallback(
    (ids: Set<string>) => {
      api
        .post<Simulation>("/plan/simulate", { completed: Array.from(ids) })
        .then(({ data }) => setSim(data))
        .catch((e: unknown) => setError(errorText(e)));
    },
    [api],
  );

  useEffect(() => {
    if (!plan) return;
    const timer = setTimeout(() => simulate(selected), 250);
    return () => clearTimeout(timer);
  }, [plan, selected, simulate]);

  const ordered = useMemo(() => plan?.actions ?? [], [plan]);
  const firstN = useMemo(() => {
    let n = 0;
    while (n < ordered.length && selected.has(ordered[n].control_id)) n++;
    return n;
  }, [ordered, selected]);

  function toggle(id: string) {
    const next = new Set(selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelected(next);
  }

  async function downloadJira() {
    setError(null);
    try {
      const { data } = await api.get<Blob>("/plan/export/jira.csv", {
        params: { controls: Array.from(selected).join(",") },
        responseType: "blob",
      });
      const url = URL.createObjectURL(data);
      const a = document.createElement("a");
      a.href = url;
      a.download = "cyberai-remediation-plan.csv";
      a.click();
      URL.revokeObjectURL(url);
      setMessage(`Exported ${selected.size} actions for Jira's CSV import.`);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function createGithubIssues() {
    if (!/^[\w.-]+\/[\w.-]+$/.test(repo) || !token) {
      setError(
        "Enter the repository as owner/name and a GitHub token with permission to create issues.",
      );
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { data } = await api.get<{ issues: Issue[] }>("/plan/issues", {
        params: { controls: Array.from(selected).join(",") },
      });
      const created: { control_id: string; reference: string }[] = [];
      for (const issue of data.issues) {
        // Sent from the browser straight to GitHub: the token never reaches Cyber.AI's server.
        const response = await fetch(
          `https://api.github.com/repos/${repo}/issues`,
          {
            method: "POST",
            headers: {
              Accept: "application/vnd.github+json",
              Authorization: `Bearer ${token}`,
              "X-GitHub-Api-Version": "2022-11-28",
            },
            body: JSON.stringify({
              title: issue.title,
              body: issue.body,
              labels: issue.labels,
            }),
          },
        );
        if (!response.ok)
          throw new Error(
            `GitHub returned ${response.status} for ${issue.control_id}`,
          );
        created.push({
          control_id: issue.control_id,
          reference: (await response.json()).html_url,
        });
      }
      await api.post("/plan/exports", { target: "github", items: created });
      setMessage(`Created ${created.length} GitHub issues in ${repo}.`);
    } catch (e) {
      setError(
        e instanceof Error && !isAxiosError(e) ? e.message : errorText(e),
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Remediation plan</h1>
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
        {message && (
          <p className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-sm">
            {message}
          </p>
        )}

        {!plan ? (
          <Loader2
            className="h-5 w-5 animate-spin text-slate-400"
            aria-label="Loading"
          />
        ) : (
          <>
            <section
              aria-labelledby="whatif-heading"
              className="space-y-4 rounded-lg border bg-white p-5"
            >
              <h2 id="whatif-heading" className="font-medium">
                What if you did these?
              </h2>
              <label className="block text-sm">
                Do the first <strong>{firstN}</strong> actions in plan order
                <input
                  type="range"
                  min={0}
                  max={ordered.length}
                  value={firstN}
                  onChange={(e) =>
                    setSelected(
                      new Set(
                        ordered
                          .slice(0, Number(e.target.value))
                          .map((a) => a.control_id),
                      ),
                    )
                  }
                  className="mt-2 w-full"
                  aria-label="Number of plan actions completed"
                />
              </label>
              {sim && (
                <dl className="grid grid-cols-2 gap-4 sm:grid-cols-4">
                  <div>
                    <dt className="text-xs text-slate-500">Score</dt>
                    <dd className="text-2xl font-semibold">
                      {sim.score_before.toFixed(0)} &rarr;{" "}
                      {sim.score_after.toFixed(0)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">
                      Expected annual loss*
                    </dt>
                    <dd className="text-2xl font-semibold">
                      {money.format(sim.expected_annual_loss_after)}
                    </dd>
                    <dd className="text-xs text-slate-500">
                      from {money.format(sim.expected_annual_loss_before)}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">
                      ATT&amp;CK techniques exposed
                    </dt>
                    <dd className="text-2xl font-semibold">
                      {sim.exposed_techniques_before} &rarr;{" "}
                      {sim.exposed_techniques_after}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-xs text-slate-500">Effort</dt>
                    <dd className="text-2xl font-semibold">
                      ~{Math.round(sim.hours)} h
                    </dd>
                  </div>
                </dl>
              )}
              {sim && (
                <p className="text-sm text-slate-600">
                  {sim.frameworks
                    .map((f) => `${f.name} ${(f.readiness * 100).toFixed(0)}%`)
                    .join(" · ")}
                </p>
              )}
              <p className="text-xs text-slate-500">
                *From illustrative loss scenarios; see the Risk page. Effort:{" "}
                {plan.effort_note}
              </p>
            </section>

            <section
              aria-labelledby="actions-heading"
              className="space-y-3 rounded-lg border bg-white p-5"
            >
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 id="actions-heading" className="font-medium">
                  {ordered.length} actions, best value per hour first
                </h2>
                <label className="text-sm">
                  Rank by{" "}
                  <select
                    value={rankBy}
                    onChange={(e) => setRankBy(e.target.value as RankBy)}
                    className="rounded border px-2 py-1"
                  >
                    <option value="balanced">score and risk</option>
                    <option value="score">compliance score</option>
                    <option value="risk">loss reduction</option>
                  </select>
                </label>
              </div>
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-slate-500">
                  <tr>
                    <th className="py-1">Do</th>
                    <th className="py-1">#</th>
                    <th className="py-1">Action</th>
                    <th className="py-1 text-right">Score</th>
                    <th className="py-1 text-right">Loss cut*</th>
                    <th className="py-1 text-right">Techniques</th>
                    <th className="py-1">Effort</th>
                  </tr>
                </thead>
                <tbody>
                  {ordered.map((a) => (
                    <tr key={a.control_id} className="border-t align-top">
                      <td className="py-2">
                        <input
                          type="checkbox"
                          checked={selected.has(a.control_id)}
                          onChange={() => toggle(a.control_id)}
                          aria-label={`Mark ${a.control_id} as done`}
                        />
                      </td>
                      <td className="py-2">{a.rank}</td>
                      <td className="py-2">
                        <span
                          className={`mr-2 rounded px-1.5 py-0.5 text-xs ${categoryStyle[a.category]}`}
                        >
                          {a.category}
                        </span>
                        {a.action}
                        <div className="text-xs text-slate-500">
                          {a.control_id} · now {a.current}
                        </div>
                      </td>
                      <td className="py-2 text-right">
                        +{a.score_gain.toFixed(1)}
                      </td>
                      <td className="py-2 text-right">
                        {money.format(a.eal_reduction)}
                      </td>
                      <td className="py-2 text-right">{a.techniques_closed}</td>
                      <td className="py-2">
                        {a.effort} (~{Math.round(a.hours)} h)
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>

            <section
              aria-labelledby="export-heading"
              className="space-y-3 rounded-lg border bg-white p-5"
            >
              <h2 id="export-heading" className="font-medium">
                Export the {selected.size} ticked actions as tickets
              </h2>
              <Button
                variant="outline"
                onClick={downloadJira}
                disabled={selected.size === 0}
              >
                <Download className="mr-2 h-4 w-4" /> Jira CSV
              </Button>
              <div className="flex flex-wrap items-end gap-2">
                <Input
                  className="max-w-xs"
                  placeholder="owner/repository"
                  value={repo}
                  onChange={(e) => setRepo(e.target.value)}
                  aria-label="GitHub repository"
                />
                <Input
                  className="max-w-xs"
                  type="password"
                  placeholder="GitHub token (issues: write)"
                  value={token}
                  onChange={(e) => setToken(e.target.value)}
                  aria-label="GitHub token"
                  autoComplete="off"
                />
                <Button
                  onClick={createGithubIssues}
                  disabled={busy || selected.size === 0}
                >
                  {busy ? (
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  ) : (
                    <Github className="mr-2 h-4 w-4" />
                  )}
                  Create GitHub issues
                </Button>
              </div>
              <p className="text-xs text-slate-500">
                The token is used by your browser to call GitHub directly and is
                not sent to or stored by Cyber.AI.
              </p>
            </section>
          </>
        )}
      </main>
    </div>
  );
}
