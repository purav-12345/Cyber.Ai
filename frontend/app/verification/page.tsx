"use client";

import { useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { Loader2, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useApi } from "@/lib/api";

type Failing = { check_id: string; resource: string; title: string };
type ControlEvidence = {
  control_id: string;
  answer: string | null;
  evidence: "pass" | "fail";
  verdict: "consistent" | "over_claim" | "under_claim" | "unanswered";
  checks: number;
  passed: number;
  failed: number;
  failing: Failing[];
  suggested_label: string;
};
type Report = {
  source: string;
  evaluated: number;
  ignored_muted_or_manual: number;
  seconds: number;
  controls: ControlEvidence[];
  summary: {
    controls_with_evidence: number;
    answered_controls: number;
    answers_verified: number;
    share_of_answers_verified: number | null;
    over_claims: number;
    under_claims: number;
    mismatch_rate: number | null;
  };
};
type Mapping = {
  prowler_version: string;
  checks_mapped: number;
  controls_covered: number;
  by_provider: Record<string, number>;
  native_aws_checks: string[];
};

const VERDICT: Record<ControlEvidence["verdict"], [string, string]> = {
  over_claim: ["Answered yes, but checks fail", "bg-red-100 text-red-800"],
  under_claim: [
    "Answered no, but every check passes",
    "bg-amber-100 text-amber-800",
  ],
  consistent: ["Evidence agrees", "bg-emerald-100 text-emerald-800"],
  unanswered: ["Not answered yet", "bg-slate-100 text-slate-700"],
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

function pct(x: number | null): string {
  return x === null ? "n/a" : `${Math.round(x * 100)}%`;
}

export default function VerificationPage() {
  const api = useApi();
  const [mapping, setMapping] = useState<Mapping | null>(null);
  const [report, setReport] = useState<Report | null>(null);
  const [file, setFile] = useState<File | null>(null);
  const [roleArn, setRoleArn] = useState("");
  const [externalId, setExternalId] = useState("");
  const [regions, setRegions] = useState("us-east-1");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<Mapping>("/verification/mapping")
      .then(({ data }) => setMapping(data))
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  async function run(kind: "prowler" | "aws") {
    setBusy(kind);
    setError(null);
    try {
      if (kind === "prowler") {
        if (!file) return;
        const form = new FormData();
        form.append("file", file);
        const { data } = await api.post<Report>("/verification/prowler", form);
        setReport(data);
      } else {
        const { data } = await api.post<Report>("/verification/aws", {
          role_arn: roleArn.trim() || null,
          external_id: externalId.trim() || null,
          regions: regions
            .split(",")
            .map((r) => r.trim())
            .filter(Boolean),
        });
        setReport(data);
      }
    } catch (e: unknown) {
      setError(errorText(e));
    } finally {
      setBusy(null);
    }
  }

  const ordered = report
    ? [...report.controls].sort(
        (a, b) =>
          Number(b.verdict === "over_claim") -
            Number(a.verdict === "over_claim") ||
          Number(b.verdict === "under_claim") -
            Number(a.verdict === "under_claim"),
      )
    : [];

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Verify answers</h1>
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
          aria-labelledby="prowler-heading"
          className="space-y-3 rounded-lg border bg-white p-5"
        >
          <h2 id="prowler-heading" className="font-medium">
            Upload a Prowler report
          </h2>
          <p className="text-sm text-slate-600">
            Run{" "}
            <a
              className="underline"
              href="https://github.com/prowler-cloud/prowler"
              target="_blank"
              rel="noreferrer"
            >
              Prowler
            </a>{" "}
            (free, open source) against AWS, Azure, GCP, Microsoft 365, GitHub
            or Okta and upload its OCSF JSON or CSV output. The report is
            compared with your answers and not stored.
            {mapping &&
              ` ${mapping.checks_mapped} checks map to ${mapping.controls_covered} controls.`}
          </p>
          <div className="flex flex-wrap items-center gap-3">
            <input
              type="file"
              accept=".json,.csv"
              aria-label="Prowler report"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              className="text-sm"
            />
            <Button
              onClick={() => run("prowler")}
              disabled={!file || busy !== null}
            >
              {busy === "prowler" ? (
                <Loader2 className="mr-2 h-4 w-4 animate-spin" />
              ) : (
                <Upload className="mr-2 h-4 w-4" />
              )}
              Compare with my answers
            </Button>
          </div>
        </section>

        <section
          aria-labelledby="aws-heading"
          className="space-y-3 rounded-lg border bg-white p-5"
        >
          <h2 id="aws-heading" className="font-medium">
            Scan AWS directly
          </h2>
          <p className="text-sm text-slate-600">
            {mapping?.native_aws_checks.length ?? 20} read-only checks run with
            the server&apos;s own credentials, optionally assuming a role with
            the AWS-managed SecurityAudit policy. No keys are entered here or
            stored. Requires ENABLE_AWS_VERIFICATION on the server.
          </p>
          <div className="grid gap-3 sm:grid-cols-3">
            <Input
              placeholder="Role ARN (optional)"
              aria-label="Role ARN"
              value={roleArn}
              onChange={(e) => setRoleArn(e.target.value)}
            />
            <Input
              placeholder="External ID (optional)"
              aria-label="External ID"
              value={externalId}
              onChange={(e) => setExternalId(e.target.value)}
            />
            <Input
              aria-label="Regions, comma-separated"
              value={regions}
              onChange={(e) => setRegions(e.target.value)}
            />
          </div>
          <Button onClick={() => run("aws")} disabled={busy !== null}>
            {busy === "aws" && (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            )}
            Run AWS checks
          </Button>
        </section>

        {report && (
          <section
            aria-labelledby="result-heading"
            className="space-y-4 rounded-lg border bg-white p-5"
          >
            <h2 id="result-heading" className="font-medium">
              Evidence vs answers
            </h2>
            <dl className="grid gap-3 text-sm sm:grid-cols-4">
              <div>
                <dt className="text-slate-500">Automated checks</dt>
                <dd className="text-lg font-semibold">{report.evaluated}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Answers verified</dt>
                <dd className="text-lg font-semibold">
                  {report.summary.answers_verified} (
                  {pct(report.summary.share_of_answers_verified)})
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Mismatch rate</dt>
                <dd className="text-lg font-semibold">
                  {pct(report.summary.mismatch_rate)}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Collection time</dt>
                <dd className="text-lg font-semibold">
                  {report.seconds.toFixed(1)} s
                </dd>
              </div>
            </dl>
            <p className="text-xs text-slate-500">
              A passing cloud check covers only the cloud part of a control, so
              treat &quot;every check passes&quot; as a prompt to review the
              answer, not proof.
            </p>
            <ul className="space-y-2">
              {ordered.map((c) => (
                <li key={c.control_id} className="rounded border p-3 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-mono">{c.control_id}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-xs ${VERDICT[c.verdict][1]}`}
                    >
                      {VERDICT[c.verdict][0]}
                    </span>
                    <span className="text-slate-600">
                      answer: {c.answer ?? "none"} · {c.passed}/{c.checks}{" "}
                      checks pass · evidence suggests {c.suggested_label}
                    </span>
                  </div>
                  {c.failing.length > 0 && (
                    <ul className="mt-2 list-disc pl-5 text-xs text-slate-600">
                      {c.failing.slice(0, 5).map((f, i) => (
                        <li key={`${f.check_id}-${i}`}>
                          {f.title || f.check_id}:{" "}
                          <span className="font-mono">{f.resource}</span>
                        </li>
                      ))}
                      {c.failing.length > 5 && <li>and {c.failed - 5} more</li>}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
      </main>
    </div>
  );
}
