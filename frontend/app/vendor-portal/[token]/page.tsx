"use client";

import { useEffect, useState } from "react";
import axios, { isAxiosError } from "axios";
import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { API_BASE_URL } from "@/lib/config";

type Question = { control_id: string; domain: string; question: string };
type Portal = {
  vendor: string;
  status: string;
  expires_at: string;
  questions: Question[];
  draft: Record<string, string>;
};

// Vendors have no account: the link token is the only credential.
const client = axios.create({ baseURL: API_BASE_URL });

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

export default function VendorPortalPage({
  params,
}: {
  params: { token: string };
}) {
  const token = encodeURIComponent(params.token);
  const [portal, setPortal] = useState<Portal | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState(false);

  useEffect(() => {
    client
      .get<Portal>(`/vendor-portal/${token}`)
      .then(({ data }) => {
        setPortal(data);
        setAnswers(data.draft);
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [token]);

  async function save() {
    setBusy("save");
    setError(null);
    try {
      await client.put(`/vendor-portal/${token}/draft`, { answers });
      setNote("Draft saved. You can come back to this link later.");
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function submit() {
    setBusy("submit");
    setError(null);
    try {
      await client.post(`/vendor-portal/${token}/submit`, { answers });
      setDone(true);
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  const answered = portal
    ? portal.questions.filter((q) => (answers[q.control_id] ?? "").trim())
        .length
    : 0;

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Security questionnaire</h1>
        {portal && (
          <p className="text-sm text-slate-600">
            For {portal.vendor} · link valid until{" "}
            {portal.expires_at.slice(0, 10)}
          </p>
        )}
      </header>
      <main className="mx-auto max-w-3xl space-y-4 px-6 py-8">
        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700"
          >
            {error}
          </p>
        )}
        {done && (
          <p className="rounded-md border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
            Thank you. Your answers have been submitted.
          </p>
        )}
        {!portal && !error && (
          <Loader2 className="h-5 w-5 animate-spin text-slate-400" />
        )}
        {portal && !done && (
          <>
            <p className="text-sm text-slate-600">
              Describe what is in place, how widely and how you know it works.
              Specific answers (&quot;MFA is enforced for all staff and admins
              through our identity provider&quot;) are assessed more accurately
              than &quot;yes&quot; or &quot;no&quot;.
            </p>
            <ol className="space-y-4">
              {portal.questions.map((q, i) => (
                <li
                  key={q.control_id}
                  className="space-y-2 rounded-lg border bg-white p-4"
                >
                  <label
                    htmlFor={`q-${q.control_id}`}
                    className="block text-sm font-medium"
                  >
                    {i + 1}. {q.question}
                  </label>
                  <textarea
                    id={`q-${q.control_id}`}
                    rows={3}
                    maxLength={4000}
                    className="w-full rounded border p-2 text-sm"
                    value={answers[q.control_id] ?? ""}
                    onChange={(e) =>
                      setAnswers({ ...answers, [q.control_id]: e.target.value })
                    }
                  />
                </li>
              ))}
            </ol>
            {note && <p className="text-sm text-slate-600">{note}</p>}
            <div className="flex items-center gap-3">
              <Button variant="outline" onClick={save} disabled={busy !== null}>
                {busy === "save" && (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                )}
                Save draft
              </Button>
              <Button
                onClick={submit}
                disabled={busy !== null || answered < portal.questions.length}
              >
                {busy === "submit" && (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                )}
                Submit ({answered}/{portal.questions.length})
              </Button>
            </div>
          </>
        )}
      </main>
    </div>
  );
}
