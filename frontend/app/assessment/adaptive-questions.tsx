"use client";

import { useState } from "react";
import { isAxiosError } from "axios";
import { Loader2, Sparkles } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Textarea } from "@/components/ui/textarea";
import { useApi } from "@/lib/api";
import {
  PolicyConflict,
  PolicyConflictNotice,
} from "@/components/policy-conflict";

type DomainEstimate = {
  domain: string;
  score: number;
  std: number;
  confident: boolean;
};
type NextStep = {
  done: boolean;
  answered: number;
  total_controls: number;
  question: { id: string; domain: string; question: string } | null;
  domains: DomainEstimate[];
  priority_domains: string[];
  estimated_readiness: { framework: string; name: string; readiness: number }[];
};
type GradeResult = {
  grade: { label: string };
  follow_up_question?: string;
  policy_conflict?: PolicyConflict | null;
};

function title(domain: string): string {
  return domain.replaceAll("_", " ");
}

export function AdaptiveQuestions() {
  const api = useApi();
  const [step, setStep] = useState<NextStep | null>(null);
  const [text, setText] = useState("");
  const [lastFollowUp, setLastFollowUp] = useState<string | null>(null);
  const [lastConflict, setLastConflict] = useState<PolicyConflict | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      const detail = isAxiosError(e) ? e.response?.data?.detail : null;
      setError(
        typeof detail === "string"
          ? detail
          : "Something went wrong. Please try again.",
      );
    } finally {
      setBusy(false);
    }
  }

  const next = () =>
    run(async () =>
      setStep((await api.get<NextStep>("/assessment/next")).data),
    );

  const submit = () =>
    run(async () => {
      if (!step?.question || !text.trim()) return;
      const { data } = await api.post<GradeResult>("/answer", {
        question: step.question.question,
        answer: text.trim(),
        control_id: step.question.id,
      });
      setLastFollowUp(data.follow_up_question ?? null);
      setLastConflict(data.policy_conflict ?? null);
      setText("");
      setStep((await api.get<NextStep>("/assessment/next")).data);
    });

  const confident = step?.domains.filter((d) => d.confident).length ?? 0;

  return (
    <section
      aria-labelledby="adaptive-heading"
      className="rounded-lg border bg-white p-5"
    >
      <h2 id="adaptive-heading" className="mb-2 text-lg font-medium">
        Adaptive questions
      </h2>
      <p className="mb-4 text-sm text-slate-600">
        Asks the question that tells us most about your riskiest domains, and
        stops as soon as every domain&apos;s score is clear. Unanswered controls
        are estimated, not assumed.
      </p>
      {!step && (
        <Button onClick={next} disabled={busy}>
          {busy ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          ) : (
            <Sparkles className="mr-2 h-4 w-4" />
          )}
          Start
        </Button>
      )}
      {error && (
        <p
          role="alert"
          className="mt-3 rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700"
        >
          {error}
        </p>
      )}
      {step && (
        <div className="space-y-4">
          <div role="status" className="text-sm text-slate-700">
            {step.answered} of {step.total_controls} controls answered ·{" "}
            {confident} of {step.domains.length} domains settled
            <Progress
              value={(confident / Math.max(step.domains.length, 1)) * 100}
              className="mt-2"
              aria-hidden
            />
          </div>
          {lastFollowUp && (
            <p className="text-xs text-slate-600">
              Follow-up on your last answer: {lastFollowUp}
            </p>
          )}
          {lastConflict && <PolicyConflictNotice conflict={lastConflict} />}
          {step.done ? (
            <p className="text-sm font-medium">
              Done: every domain is settled after {step.answered} answers. The
              remaining controls are estimated below.
            </p>
          ) : (
            step.question && (
              <div>
                <p className="text-xs uppercase tracking-wide text-slate-500">
                  {title(step.question.domain)}
                  {step.priority_domains.includes(step.question.domain) &&
                    " · weakly covered by your policies"}
                </p>
                <p className="mt-1 text-sm font-medium">
                  {step.question.question}
                </p>
                <div className="mt-2 flex gap-2">
                  <Textarea
                    aria-label="Your answer"
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    rows={2}
                    maxLength={2000}
                  />
                  <Button onClick={submit} disabled={busy || !text.trim()}>
                    {busy ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      "Answer"
                    )}
                  </Button>
                </div>
              </div>
            )
          )}
          <div>
            <h3 className="mb-1 text-sm font-medium">
              Estimated readiness so far
            </h3>
            <ul className="grid grid-cols-2 gap-2 text-xs text-slate-700 sm:grid-cols-4">
              {step.estimated_readiness.map((r) => (
                <li key={r.framework} className="rounded border p-2">
                  {r.name}: <strong>{Math.round(r.readiness * 100)}%</strong>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </section>
  );
}
