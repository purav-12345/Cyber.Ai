"use client";

import { useEffect, useState } from "react";
import { AlertTriangle } from "lucide-react";

import { useApi } from "@/lib/api";

export type PolicyConflict = {
  control_id: string;
  contradiction: number;
  policy_label: string | null;
  answer_label: string;
  policy_sentence: string | null;
  answer_sentence: string | null;
  citation: {
    document: string;
    page: number | null;
    section: string | null;
    quote: string;
  } | null;
  reason: string;
};

/** Shown when an answer disagrees with what the organisation's own documents say. */
export function PolicyConflictNotice({
  conflict,
}: {
  conflict: PolicyConflict;
}) {
  const quote = conflict.policy_sentence ?? conflict.citation?.quote;
  return (
    <div
      role="status"
      className="mt-2 rounded-md border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900"
    >
      <p className="flex items-center gap-1 font-medium">
        <AlertTriangle className="h-3.5 w-3.5" aria-hidden /> Your policy says
        otherwise ({conflict.control_id})
      </p>
      {quote && (
        <p className="mt-1">
          Policy
          {conflict.citation &&
            ` (${conflict.citation.document}${conflict.citation.page ? `, p. ${conflict.citation.page}` : ""})`}
          : &ldquo;{quote}&rdquo;
        </p>
      )}
      {conflict.answer_sentence && (
        <p className="mt-1">Answer: &ldquo;{conflict.answer_sentence}&rdquo;</p>
      )}
      <p className="mt-1 text-amber-800">
        Either practice falls short of the policy or the policy needs updating:
        auditors flag both.
      </p>
    </div>
  );
}

/** Every answer that currently contradicts the uploaded policies. */
export function PolicyConflictList() {
  const api = useApi();
  const [data, setData] = useState<{
    checked: number;
    contradictions: PolicyConflict[];
  } | null>(null);

  useEffect(() => {
    api
      .get<{ checked: number; contradictions: PolicyConflict[] }>(
        "/contradictions",
      )
      .then(({ data }) => setData(data))
      .catch(() => setData(null));
  }, [api]);

  if (!data || data.contradictions.length === 0) return null;
  return (
    <section
      aria-labelledby="conflicts-heading"
      className="rounded-lg border bg-white p-5"
    >
      <h2 id="conflicts-heading" className="text-lg font-medium">
        Answers that contradict your policies ({data.contradictions.length} of{" "}
        {data.checked} checked)
      </h2>
      {data.contradictions.map((c) => (
        <PolicyConflictNotice key={c.control_id} conflict={c} />
      ))}
    </section>
  );
}
