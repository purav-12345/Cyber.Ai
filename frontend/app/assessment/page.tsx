"use client";

import { useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { CheckCircle2, FileSearch, Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/lib/api";

import { AdaptiveQuestions } from "./adaptive-questions";
import {
  PolicyConflict,
  PolicyConflictList,
  PolicyConflictNotice,
} from "@/components/policy-conflict";

type Citation = {
  document: string;
  page: number | null;
  section: string;
  quote: string;
};
type Draft = {
  control_id: string;
  status: "drafted" | "suggested" | "no_evidence";
  label: "yes" | "partial" | "no" | "unknown" | null;
  maturity: number | null;
  confidence: number;
  citations: Citation[];
};
type Summary = {
  controls: number;
  drafted: number;
  questions_to_ask: number;
  auto_answered_share: number;
};
type Question = { id: string; topic: string; question: string };
type GradeResult = {
  grade: { label: string; maturity: number | null };
  follow_up_question?: string;
  policy_conflict?: PolicyConflict | null;
};

const LABEL_TEXT: Record<string, string> = {
  yes: "In place",
  partial: "Partly in place",
  no: "Not in place",
  unknown: "Unknown",
};

function message(error: unknown): string {
  const detail = isAxiosError(error) ? error.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

export default function AssessmentPage() {
  const api = useApi();
  const [questions, setQuestions] = useState<Record<string, Question>>({});
  const [drafts, setDrafts] = useState<Draft[] | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [results, setResults] = useState<Record<string, GradeResult>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function draftFromDocuments() {
    setBusy("draft");
    setError(null);
    try {
      const [{ data: q }, { data }] = await Promise.all([
        api.get<{ questions: Question[] }>("/questions"),
        api.post<{ summary: Summary; drafts: Draft[] }>("/prefill"),
      ]);
      setQuestions(Object.fromEntries(q.questions.map((x) => [x.id, x])));
      setDrafts(data.drafts);
      setSummary(data.summary);
      setSelected(
        new Set(
          data.drafts
            .filter((d) => d.status === "drafted")
            .map((d) => d.control_id),
        ),
      );
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(null);
    }
  }

  async function acceptSelected() {
    if (!drafts) return;
    setBusy("accept");
    setError(null);
    try {
      const chosen = drafts.filter(
        (d) => selected.has(d.control_id) && d.label,
      );
      await api.post("/prefill/accept", {
        drafts: chosen.map((d) => ({
          control_id: d.control_id,
          label: d.label,
          maturity: d.maturity,
          evidence: d.citations[0]?.quote ?? "",
        })),
      });
      setDrafts(drafts.filter((d) => !selected.has(d.control_id)));
      setSelected(new Set());
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(null);
    }
  }

  async function answer(controlId: string) {
    const text = answers[controlId]?.trim();
    if (!text) return;
    setBusy(controlId);
    setError(null);
    try {
      const { data } = await api.post<GradeResult>("/answer", {
        question: questions[controlId]?.question ?? controlId,
        answer: text,
        control_id: controlId,
      });
      setResults((r) => ({ ...r, [controlId]: data }));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(null);
    }
  }

  const proposed = drafts?.filter((d) => d.status === "drafted") ?? [];
  const toAsk = drafts?.filter((d) => d.status !== "drafted") ?? [];

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Assessment</h1>
        <UserButton />
      </header>

      <main className="mx-auto max-w-5xl space-y-8 px-6 py-8">
        <section className="rounded-lg border bg-white p-5">
          <p className="mb-4 text-sm text-slate-600">
            Cyber.AI reads your uploaded policies, drafts an answer for every
            control with the passage it relied on, and only asks you about the
            controls your documents do not clearly settle.
          </p>
          <Button onClick={draftFromDocuments} disabled={busy !== null}>
            {busy === "draft" ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : (
              <FileSearch className="mr-2 h-4 w-4" />
            )}
            Draft answers from my documents
          </Button>
          {summary && (
            <p className="mt-4 text-sm" role="status">
              <strong>{summary.drafted}</strong> of {summary.controls} answers
              drafted from your documents.{" "}
              <strong>{summary.questions_to_ask}</strong> questions left to
              answer.
            </p>
          )}
        </section>

        <AdaptiveQuestions />
        <PolicyConflictList />

        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </p>
        )}

        {proposed.length > 0 && (
          <section aria-labelledby="drafts-heading">
            <div className="mb-3 flex items-center justify-between">
              <h2 id="drafts-heading" className="text-lg font-medium">
                Drafted from your documents
              </h2>
              <Button
                onClick={acceptSelected}
                disabled={busy !== null || selected.size === 0}
                size="sm"
              >
                <CheckCircle2 className="mr-2 h-4 w-4" />
                Accept {selected.size} selected
              </Button>
            </div>
            <ul className="space-y-3">
              {proposed.map((d) => (
                <li
                  key={d.control_id}
                  className="rounded-md border bg-white p-4"
                >
                  <label className="flex gap-3">
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={selected.has(d.control_id)}
                      onChange={(e) => {
                        const next = new Set(selected);
                        if (e.target.checked) next.add(d.control_id);
                        else next.delete(d.control_id);
                        setSelected(next);
                      }}
                    />
                    <span className="flex-1">
                      <span className="block text-sm font-medium">
                        {questions[d.control_id]?.question}
                      </span>
                      <span className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                        <Badge
                          variant={d.label === "yes" ? "default" : "secondary"}
                        >
                          {LABEL_TEXT[d.label ?? "unknown"]}
                        </Badge>
                        {d.maturity !== null && (
                          <span>maturity {d.maturity}/5</span>
                        )}
                        {d.citations[0] && (
                          <span>
                            {d.citations[0].document}
                            {d.citations[0].page
                              ? `, page ${d.citations[0].page}`
                              : ""}
                          </span>
                        )}
                      </span>
                      {d.citations[0] && (
                        <blockquote className="mt-2 border-l-2 pl-3 text-sm text-slate-700">
                          {d.citations[0].quote}
                        </blockquote>
                      )}
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </section>
        )}

        {toAsk.length > 0 && (
          <section aria-labelledby="ask-heading">
            <h2 id="ask-heading" className="mb-3 text-lg font-medium">
              Questions for you ({toAsk.length})
            </h2>
            <ul className="space-y-3">
              {toAsk.map((d) => {
                const result = results[d.control_id];
                return (
                  <li
                    key={d.control_id}
                    className="rounded-md border bg-white p-4"
                  >
                    <p className="text-sm font-medium">
                      {questions[d.control_id]?.question}
                    </p>
                    {d.status === "suggested" && d.citations[0] && (
                      <p className="mt-1 text-xs text-slate-500">
                        Possibly relevant: “{d.citations[0].quote}” (
                        {d.citations[0].document})
                      </p>
                    )}
                    <div className="mt-2 flex gap-2">
                      <Textarea
                        aria-label={`Answer for ${d.control_id}`}
                        value={answers[d.control_id] ?? ""}
                        onChange={(e) =>
                          setAnswers((a) => ({
                            ...a,
                            [d.control_id]: e.target.value,
                          }))
                        }
                        rows={2}
                        maxLength={2000}
                      />
                      <Button
                        onClick={() => answer(d.control_id)}
                        disabled={busy !== null}
                      >
                        {busy === d.control_id ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          "Save"
                        )}
                      </Button>
                    </div>
                    {result && (
                      <p className="mt-2 text-xs text-slate-600">
                        Recorded as{" "}
                        <strong>{LABEL_TEXT[result.grade.label]}</strong>
                        {result.grade.maturity !== null &&
                          ` (maturity ${result.grade.maturity}/5)`}
                        .
                        {result.follow_up_question && (
                          <> Follow-up: {result.follow_up_question}</>
                        )}
                      </p>
                    )}
                    {result?.policy_conflict && (
                      <PolicyConflictNotice conflict={result.policy_conflict} />
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        )}
      </main>
    </div>
  );
}
