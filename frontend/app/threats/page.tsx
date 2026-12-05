"use client";

import { useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Loader2, Search } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type Technique = { id: string; name: string; tactics: string[]; groups: number; example_groups: string[]; path?: string[] };
type Exposure = {
  counts: { mitigated: number; partially_mitigated: number; exposed: number; out_of_scope: number };
  exposed: Technique[];
  missing_controls: string[];
};
type Answer = { answer: string; controls: string[] };

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string" ? detail : "Something went wrong. Please try again.";
}

function attackUrl(id: string): string {
  return `https://attack.mitre.org/techniques/${id.replace(".", "/")}/`;
}

export default function ThreatsPage() {
  const api = useApi();
  const [exposure, setExposure] = useState<Exposure | null>(null);
  const [question, setQuestion] = useState("What breaks if MFA is missing?");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<Exposure>("/graph/exposure", { params: { limit: 25 } })
      .then(({ data }) => setExposure(data))
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  async function ask() {
    setBusy(true);
    setError(null);
    try {
      setAnswer((await api.post<Answer>("/graph/ask", { question })).data);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Attack techniques left open</h1>
        <UserButton />
      </header>

      <main className="mx-auto max-w-5xl space-y-8 px-6 py-8">
        <p className="text-sm text-slate-600">
          Your answers are linked to MITRE ATT&amp;CK: each control implements ATT&amp;CK mitigations, which counter
          specific attacker techniques used by known threat groups. Techniques with no mitigation in place are listed
          below, most widely used first.
        </p>

        {error && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {error}
          </p>
        )}

        <section aria-labelledby="ask-heading" className="rounded-lg border bg-white p-5">
          <h2 id="ask-heading" className="mb-3 font-medium">
            Ask the graph
          </h2>
          <form
            className="flex gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              void ask();
            }}
          >
            <Input
              aria-label="Question"
              value={question}
              maxLength={500}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. What breaks if we stop patching? How is T1078 mitigated?"
            />
            <Button type="submit" disabled={busy || question.trim().length < 3}>
              {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />}
            </Button>
          </form>
          {answer && <p className="mt-3 text-sm text-slate-800">{answer.answer}</p>}
        </section>

        {!exposure && !error && <p className="text-sm text-slate-500">Loading…</p>}
        {exposure && (
          <section aria-labelledby="exposed-heading">
            <h2 id="exposed-heading" className="mb-1 font-medium">
              {exposure.counts.exposed} techniques exposed
            </h2>
            <p className="mb-3 text-xs text-slate-500">
              {exposure.counts.mitigated} mitigated · {exposure.counts.partially_mitigated} partly mitigated ·{" "}
              {exposure.counts.out_of_scope} outside what the questionnaire covers
            </p>
            <ul className="space-y-2">
              {exposure.exposed.map((t) => (
                <li key={t.id} className="rounded-md border bg-white p-3 text-sm">
                  <a className="font-medium underline" href={attackUrl(t.id)} target="_blank" rel="noreferrer noopener">
                    {t.id} {t.name}
                  </a>
                  <span className="ml-2 text-xs text-slate-500">{t.tactics.join(", ")}</span>
                  <p className="mt-1 text-xs text-slate-600">
                    Used by {t.groups} known groups{t.example_groups.length > 0 && `, e.g. ${t.example_groups.join(", ")}`}.
                  </p>
                  {t.path && t.path.length > 0 && (
                    <details className="mt-1 text-xs text-slate-500">
                      <summary>Why it is open</summary>
                      <ul className="ml-4 list-disc">
                        {t.path.slice(0, 6).map((p) => (
                          <li key={p}>{p}</li>
                        ))}
                      </ul>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        <p className="text-xs text-slate-400">
          MITRE ATT&amp;CK® and D3FEND™ © The MITRE Corporation. The control-to-mitigation mapping is Cyber.AI&apos;s own.
        </p>
      </main>
    </div>
  );
}
