"use client";

import { useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { FileDown, Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type Template = {
  domain: string;
  title: string;
  controls: number;
  controls_with_statements: number;
};
type Overview = {
  documents_uploaded: boolean;
  missing: string[];
  templates: Template[];
};
type Generated = {
  document_id: number;
  title: string;
  markdown: string;
  words: number;
};
type Details = {
  org_name: string;
  industry: string;
  framework: string;
  security_owner: string;
  it_owner: string;
};

const FRAMEWORKS: Record<string, string> = {
  iso_27001_2022: "ISO/IEC 27001:2022",
  nist_csf_2_0: "NIST CSF 2.0",
  cis_v8: "CIS Controls v8",
  soc2: "SOC 2",
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

export default function PoliciesPage() {
  const api = useApi();
  const [overview, setOverview] = useState<Overview | null>(null);
  const [details, setDetails] = useState<Details>({
    org_name: "",
    industry: "",
    framework: "iso_27001_2022",
    security_owner: "the Information Security Lead",
    it_owner: "the IT Manager",
  });
  const [doc, setDoc] = useState<Generated | null>(null);
  const [source, setSource] = useState<{ path: string; body: object } | null>(
    null,
  );
  const [busy, setBusy] = useState<string | null>(null);
  const [rating, setRating] = useState(0);
  const [hours, setHours] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<Overview>("/generate/policies")
      .then(({ data }) => setOverview(data))
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  function payload() {
    return { ...details, org_name: details.org_name || "the Organisation" };
  }

  async function generate(path: string, body: object, key: string) {
    setBusy(key);
    setError(null);
    setNote(null);
    setRating(0);
    try {
      setDoc((await api.post<Generated>(path, body)).data);
      setSource({ path, body });
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  async function download(format: "docx" | "markdown") {
    if (!doc || !source) return;
    const { path, body } = source;
    try {
      const { data } = await api.post<Blob>(path, body, {
        params: { format },
        responseType: "blob",
      });
      const url = URL.createObjectURL(data);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${doc.title}.${format === "docx" ? "docx" : "md"}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function review() {
    if (!doc || rating < 1) return;
    try {
      await api.post(`/generate/documents/${doc.document_id}/review`, {
        rating,
        hours_to_draft: hours ? Number(hours) : null,
      });
      setNote("Thanks: your review was recorded.");
    } catch (e) {
      setError(errorText(e));
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">
          Policies and tabletop exercises
        </h1>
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
          aria-labelledby="details-heading"
          className="space-y-3 rounded-lg border bg-white p-5"
        >
          <h2 id="details-heading" className="font-medium">
            Your organisation
          </h2>
          <div className="grid gap-3 sm:grid-cols-2">
            <Input
              placeholder="Organisation name"
              aria-label="Organisation name"
              maxLength={120}
              value={details.org_name}
              onChange={(e) =>
                setDetails({ ...details, org_name: e.target.value })
              }
            />
            <Input
              placeholder="Industry (optional)"
              aria-label="Industry"
              maxLength={80}
              value={details.industry}
              onChange={(e) =>
                setDetails({ ...details, industry: e.target.value })
              }
            />
            <Input
              aria-label="Security owner"
              maxLength={120}
              value={details.security_owner}
              onChange={(e) =>
                setDetails({ ...details, security_owner: e.target.value })
              }
            />
            <Input
              aria-label="IT owner"
              maxLength={120}
              value={details.it_owner}
              onChange={(e) =>
                setDetails({ ...details, it_owner: e.target.value })
              }
            />
            <label className="text-sm">
              Reference framework{" "}
              <select
                className="rounded border px-2 py-1"
                value={details.framework}
                onChange={(e) =>
                  setDetails({ ...details, framework: e.target.value })
                }
              >
                {Object.entries(FRAMEWORKS).map(([id, name]) => (
                  <option key={id} value={id}>
                    {name}
                  </option>
                ))}
              </select>
            </label>
          </div>
        </section>

        <section
          aria-labelledby="policies-heading"
          className="space-y-3 rounded-lg border bg-white p-5"
        >
          <h2 id="policies-heading" className="font-medium">
            Policies
          </h2>
          {!overview ? (
            <Loader2
              className="h-5 w-5 animate-spin text-slate-400"
              aria-label="Loading"
            />
          ) : (
            <>
              <p className="text-sm text-slate-600">
                {overview.documents_uploaded
                  ? `Your documents do not cover ${overview.missing.length} of 12 domains; those are listed first.`
                  : "No documents uploaded yet, so every domain is listed as missing."}
              </p>
              <ul className="grid gap-2 sm:grid-cols-2">
                {[...overview.templates]
                  .sort(
                    (a, b) =>
                      Number(!overview.missing.includes(a.domain)) -
                      Number(!overview.missing.includes(b.domain)),
                  )
                  .map((t) => (
                    <li
                      key={t.domain}
                      className="flex items-center justify-between rounded border p-2 text-sm"
                    >
                      <span>
                        {t.title}
                        {overview.missing.includes(t.domain) && (
                          <span className="ml-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">
                            missing
                          </span>
                        )}
                      </span>
                      <Button
                        size="sm"
                        variant="outline"
                        disabled={busy !== null}
                        onClick={() =>
                          generate(
                            "/generate/policy",
                            { domain: t.domain, details: payload() },
                            t.domain,
                          )
                        }
                      >
                        {busy === t.domain ? (
                          <Loader2 className="h-4 w-4 animate-spin" />
                        ) : (
                          "Draft"
                        )}
                      </Button>
                    </li>
                  ))}
              </ul>
            </>
          )}
        </section>

        <section
          aria-labelledby="tabletop-heading"
          className="space-y-3 rounded-lg border bg-white p-5"
        >
          <h2 id="tabletop-heading" className="font-medium">
            Tabletop exercise
          </h2>
          <p className="text-sm text-slate-600">
            A facilitated discussion built from the MITRE ATT&amp;CK techniques
            your answers leave you most exposed to, in the structure of
            CISA&apos;s Tabletop Exercise Packages.
          </p>
          <Button
            disabled={busy !== null}
            onClick={() =>
              generate("/generate/tabletop", { details: payload() }, "tabletop")
            }
          >
            {busy === "tabletop" && (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            )}{" "}
            Build exercise
          </Button>
        </section>

        {doc && (
          <section
            aria-labelledby="draft-heading"
            className="space-y-3 rounded-lg border bg-white p-5"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 id="draft-heading" className="font-medium">
                {doc.title}{" "}
                <span className="text-xs text-slate-500">
                  ({doc.words} words, draft)
                </span>
              </h2>
              <div className="flex gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => download("docx")}
                >
                  <FileDown className="mr-1 h-4 w-4" /> Word
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => download("markdown")}
                >
                  <FileDown className="mr-1 h-4 w-4" /> Markdown
                </Button>
              </div>
            </div>
            <pre className="max-h-[32rem] overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs">
              {doc.markdown}
            </pre>
            <div className="flex flex-wrap items-center gap-2 text-sm">
              <span>Rate this draft:</span>
              {[1, 2, 3, 4, 5].map((n) => (
                <Button
                  key={n}
                  size="sm"
                  variant={rating === n ? "default" : "outline"}
                  onClick={() => setRating(n)}
                  aria-label={`Rate ${n} out of 5`}
                >
                  {n}
                </Button>
              ))}
              <Input
                className="w-56"
                type="number"
                min={0}
                max={1000}
                placeholder="Hours to write it by hand"
                aria-label="Hours it would take to write by hand"
                value={hours}
                onChange={(e) => setHours(e.target.value)}
              />
              <Button size="sm" onClick={review} disabled={rating < 1}>
                Save review
              </Button>
              {note && <span className="text-emerald-700">{note}</span>}
            </div>
          </section>
        )}
      </main>
    </div>
  );
}
