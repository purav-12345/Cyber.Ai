"use client";

import { useCallback, useEffect, useState } from "react";
import { DEMO_MODE, UserButton, startFreshWorkspace } from "@/lib/auth";
import Link from "next/link";
import { isAxiosError } from "axios";
import { FileText, Loader2, RotateCcw, Search, Trash2, Upload } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type DocumentInfo = {
  id: string;
  filename: string;
  pages: number | null;
  characters: number;
  parser: string;
  redactions?: Record<string, number>;
  created_at: string;
};

type Citation = {
  chunk_id: string;
  document: string;
  page: number | null;
  section: string;
  quote: string;
};

type Job = {
  id: string;
  filename: string;
  status: "queued" | "parsing" | "indexing" | "done" | "failed";
  progress: number;
  message: string | null;
};

const POLL_MS = 1000;
const SAMPLE_POLICIES = [
  "cedarpoint-law-partners-policy.md",
  "northwind-credit-union-policy.md",
  "highland-technologies-policy.md",
];
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

type Answer = {
  answer: string;
  mode: "llm" | "extractive" | "none";
  citations: Citation[];
};

function errorMessage(error: unknown): string {
  if (isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === "string") return detail;
    if (error.response?.status === 429)
      return "Too many requests, please wait a moment.";
  }
  return "Something went wrong. Please try again.";
}

export default function DocumentsPage() {
  const api = useApi();
  const [documents, setDocuments] = useState<DocumentInfo[]>([]);
  const [uploading, setUploading] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [removing, setRemoving] = useState<string | null>(null);
  const [confirmFresh, setConfirmFresh] = useState(false);
  const samples = documents.filter((d) => SAMPLE_POLICIES.includes(d.filename));

  const refresh = useCallback(async () => {
    try {
      const { data } = await api.get<{ documents: DocumentInfo[] }>(
        "/documents",
      );
      setDocuments(data.documents);
    } catch (e) {
      setError(errorMessage(e));
    }
  }, [api]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  async function upload(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setUploading(true);
    setError(null);
    try {
      await uploadFile(file);
      await refresh();
    } catch (e) {
      setError(e instanceof Error && !isAxiosError(e) ? e.message : errorMessage(e));
    } finally {
      setUploading(false);
    }
  }

  // Three policies of fictional companies (from the evaluation set), for trying the demo.
  async function loadSamples() {
    setUploading(true);
    setError(null);
    try {
      for (const name of SAMPLE_POLICIES) {
        const res = await fetch(`/samples/${name}`);
        if (!res.ok) throw new Error(`Could not load ${name}`);
        await uploadFile(new File([await res.blob()], name, { type: "text/markdown" }));
        await refresh();
      }
    } catch (e) {
      setError(e instanceof Error && !isAxiosError(e) ? e.message : errorMessage(e));
    } finally {
      setUploading(false);
    }
  }

  // Returns once the document is indexed. A background upload (202) returns a job to poll;
  // a host that parses inside the request (the serverless demo) returns the result directly.
  async function uploadFile(file: File) {
    const form = new FormData();
    form.append("file", file);
    const { data } = await api.post<{ job?: Job }>("/upload", form, {
      params: { background: true },
    });
    let current = data.job;
    if (!current) return;
    setJob(current);
    try {
      while (current.status !== "done" && current.status !== "failed") {
        await sleep(POLL_MS);
        current = (await api.get<Job>(`/jobs/${current.id}`)).data;
        setJob(current);
      }
    } finally {
      setJob(null);
    }
    if (current.status === "failed") {
      throw new Error(current.message ?? `${file.name} could not be read.`);
    }
  }

  async function remove(ids: string[]) {
    setError(null);
    setRemoving(ids.length === 1 ? ids[0] : "samples");
    try {
      for (const id of ids) await api.delete(`/documents/${id}`);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setRemoving(null);
      await refresh();
    }
  }

  // Demo mode: a new workspace, so results come only from what the user uploads next.
  async function startFresh() {
    startFreshWorkspace();
    setConfirmFresh(false);
    setAnswer(null);
    setQuestion("");
    setError(null);
    await refresh();
  }

  async function ask(event: React.FormEvent) {
    event.preventDefault();
    if (question.trim().length < 2) return;
    setAsking(true);
    setError(null);
    try {
      const { data } = await api.post<Answer>("/ask", { question });
      setAnswer(data);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setAsking(false);
    }
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Policy documents</h1>
        <UserButton />
      </header>

      <main className="mx-auto grid max-w-6xl gap-8 px-6 py-8 md:grid-cols-5">
        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700 md:col-span-5"
          >
            {error}
          </p>
        )}
        <section className="md:col-span-2" aria-labelledby="documents-heading">
          <div className="mb-4 flex items-center justify-between">
            <h2 id="documents-heading" className="text-lg font-medium">
              Your documents
            </h2>
            <Button asChild variant="outline" size="sm" disabled={uploading}>
              <label className="cursor-pointer">
                {uploading ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <Upload className="mr-2 h-4 w-4" />
                )}
                Upload
                <input
                  type="file"
                  className="sr-only"
                  accept=".pdf,.docx,.txt,.md,.xlsx,.csv,.png,.jpg,.jpeg"
                  onChange={upload}
                  disabled={uploading}
                />
              </label>
            </Button>
          </div>
          {job && (
            <div
              className="mb-3 rounded-md border bg-white p-3 text-sm"
              aria-live="polite"
            >
              <div className="mb-1 flex justify-between">
                <span className="truncate">{job.filename}</span>
                <span className="text-slate-500">
                  {Math.round(job.progress * 100)}%
                </span>
              </div>
              <div className="h-1.5 rounded bg-slate-200">
                <div
                  className="h-1.5 rounded bg-slate-900 transition-all"
                  style={{ width: `${job.progress * 100}%` }}
                />
              </div>
              {job.message && (
                <p className="mt-1 text-xs text-slate-500">{job.message}</p>
              )}
            </div>
          )}
          {documents.length === 0 ? (
            <div className="space-y-3 text-sm text-slate-500">
              <p>
                Upload your security policies (PDF, Word, Excel, CSV, Markdown,
                text, or scanned PDFs and images) to search them and get cited
                answers.
              </p>
              <p>No policy to hand? Try three sample policies of fictional companies.</p>
              <Button onClick={loadSamples} disabled={uploading} size="sm">
                {uploading ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                ) : (
                  <FileText className="mr-2 h-4 w-4" />
                )}
                Load sample policies
              </Button>
            </div>
          ) : (
            <>
            {samples.length > 0 && (
              <div className="mb-3 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
                <p>
                  {samples.length === documents.length
                    ? "These are sample policies of fictional companies. "
                    : "The sample policies are still here, so they count in every result alongside your documents. "}
                  Remove them to assess only your own documents.
                </p>
                <Button
                  variant="outline"
                  size="sm"
                  className="mt-2 bg-white"
                  disabled={removing !== null}
                  onClick={() => remove(samples.map((d) => d.id))}
                >
                  {removing === "samples" ? (
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                  ) : (
                    <Trash2 className="mr-2 h-4 w-4" />
                  )}
                  Remove sample policies
                </Button>
              </div>
            )}
            <ul className="space-y-2">
              {documents.map((doc) => (
                <li
                  key={doc.id}
                  className="flex items-center gap-3 rounded-md border bg-white p-3"
                >
                  <FileText
                    className="h-5 w-5 shrink-0 text-slate-400"
                    aria-hidden
                  />
                  <div className="min-w-0 flex-1">
                    <p className="flex items-center gap-2 text-sm font-medium">
                      <span className="truncate">{doc.filename}</span>
                      {SAMPLE_POLICIES.includes(doc.filename) && (
                        <Badge variant="secondary">Sample</Badge>
                      )}
                    </p>
                    <p className="text-xs text-slate-500">
                      {doc.pages ? `${doc.pages} pages · ` : ""}
                      {new Date(doc.created_at).toLocaleDateString()}
                    </p>
                    {doc.redactions &&
                      Object.keys(doc.redactions).length > 0 && (
                        <p
                          className="text-xs text-emerald-700"
                          title="Replaced with placeholders before indexing; the AI never sees these values"
                        >
                          Redacted:{" "}
                          {Object.entries(doc.redactions)
                            .map(
                              ([type, n]) =>
                                `${n} ${type.toLowerCase().replaceAll("_", " ")}`,
                            )
                            .join(", ")}
                        </p>
                      )}
                  </div>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={`Delete ${doc.filename}`}
                    disabled={removing !== null}
                    onClick={() => remove([doc.id])}
                  >
                    {removing === doc.id ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <Trash2 className="h-4 w-4" />
                    )}
                  </Button>
                </li>
              ))}
            </ul>
            </>
          )}
          {DEMO_MODE && (
            <div className="mt-4 rounded-md border bg-white p-3 text-sm">
              {confirmFresh ? (
                <>
                  <p className="text-slate-700">
                    Clear every document, answer and result in this browser&apos;s
                    workspace and start again?
                  </p>
                  <div className="mt-2 flex gap-2">
                    <Button size="sm" variant="destructive" onClick={startFresh}>
                      Yes, start fresh
                    </Button>
                    <Button size="sm" variant="outline" onClick={() => setConfirmFresh(false)}>
                      Cancel
                    </Button>
                  </div>
                </>
              ) : (
                <div className="flex items-center justify-between gap-3">
                  <p className="text-slate-500">
                    Results use only the documents and answers in this workspace.
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => setConfirmFresh(true)}
                    disabled={uploading}
                  >
                    <RotateCcw className="mr-2 h-4 w-4" />
                    Start fresh
                  </Button>
                </div>
              )}
            </div>
          )}
          <p className="mt-4 text-xs text-slate-500">
            Want to see it find problems? Download a{" "}
            <a
              href="/samples/brightwater-logistics-flawed-policy.pdf"
              download
              className="underline hover:text-slate-700"
            >
              policy with deliberate weaknesses (PDF)
            </a>{" "}
            (a fictional company) and upload it. Then delete it and upload its{" "}
            <a
              href="/samples/brightwater-logistics-revised-policy.pdf"
              download
              className="underline hover:text-slate-700"
            >
              revised version (PDF)
            </a>{" "}
            to see the gaps close.
          </p>
        </section>

        <section className="md:col-span-3" aria-labelledby="ask-heading">
          <div className="mb-4 flex items-center justify-between">
            <h2 id="ask-heading" className="text-lg font-medium">
              Ask your documents
            </h2>
            <Link href="/chat" className="text-sm text-slate-600 underline">
              Open chat with saved conversations
            </Link>
          </div>
          <form onSubmit={ask} className="flex gap-2">
            <Input
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="e.g. Who must be notified when an incident is suspected?"
              aria-label="Question"
              maxLength={1000}
            />
            <Button type="submit" disabled={asking || documents.length === 0}>
              {asking ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Search className="h-4 w-4" />
              )}
              <span className="ml-2">Ask</span>
            </Button>
          </form>

          {answer && (
            <div className="mt-6 space-y-4">
              {answer.mode === "llm" && (
                <p className="whitespace-pre-wrap rounded-md bg-white p-4 shadow-sm">
                  {answer.answer}
                </p>
              )}
              {answer.mode === "none" && (
                <p className="text-sm text-slate-500">{answer.answer}</p>
              )}
              {answer.citations.length > 0 && (
                <div>
                  <h3 className="mb-2 text-sm font-medium text-slate-600">
                    {answer.mode === "llm"
                      ? "Sources"
                      : "Most relevant passages"}
                  </h3>
                  <ol className="space-y-3">
                    {answer.citations.map((c, i) => (
                      <li
                        key={c.chunk_id}
                        className="rounded-md border bg-white p-3"
                      >
                        <div className="mb-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                          <Badge variant="secondary">[{i + 1}]</Badge>
                          <span className="font-medium text-slate-700">
                            {c.document}
                          </span>
                          {c.page && <span>page {c.page}</span>}
                          {c.section && (
                            <span className="truncate">· {c.section}</span>
                          )}
                        </div>
                        <blockquote className="text-sm text-slate-800">
                          {c.quote}
                        </blockquote>
                      </li>
                    ))}
                  </ol>
                </div>
              )}
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
