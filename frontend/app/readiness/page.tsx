"use client";

import { useEffect, useState } from "react";
import { UserButton } from "@clerk/nextjs";
import { isAxiosError } from "axios";
import { ShieldCheck } from "lucide-react";

import { Progress } from "@/components/ui/progress";
import { useApi } from "@/lib/api";

type FrameworkReadiness = {
  framework: string;
  name: string;
  readiness: number;
  requirements: number;
  covered_requirements: number;
  met_requirements: number;
  assessed_controls: number;
  total_controls: number;
};

function percent(value: number): string {
  return `${Math.round(value * 100)}%`;
}

export default function ReadinessPage() {
  const api = useApi();
  const [frameworks, setFrameworks] = useState<FrameworkReadiness[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .get<{ frameworks: FrameworkReadiness[] }>("/readiness")
      .then(({ data }) => setFrameworks(data.frameworks))
      .catch((e: unknown) => {
        const detail = isAxiosError(e) ? e.response?.data?.detail : null;
        setError(typeof detail === "string" ? detail : "Could not load readiness. Please try again.");
      });
  }, [api]);

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Compliance readiness</h1>
        <UserButton />
      </header>

      <main className="mx-auto max-w-4xl px-6 py-8">
        <p className="mb-6 text-sm text-slate-600">
          Each questionnaire answer counts towards every framework its control maps to. Readiness is the share of
          covered requirements your answers satisfy (partial answers count half).
        </p>

        {error && (
          <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-700">
            {error}
          </p>
        )}
        {!frameworks && !error && <p className="text-sm text-slate-500">Loading…</p>}

        <ul className="grid gap-4 sm:grid-cols-2">
          {frameworks?.map((f) => (
            <li key={f.framework} className="rounded-lg border bg-white p-5 shadow-sm">
              <div className="mb-3 flex items-start justify-between gap-3">
                <h2 className="font-medium">{f.name}</h2>
                <ShieldCheck className="h-5 w-5 shrink-0 text-slate-400" aria-hidden />
              </div>
              <p className="text-3xl font-semibold" aria-label={`${f.name} readiness ${percent(f.readiness)}`}>
                {percent(f.readiness)}
                <span className="ml-1 text-sm font-normal text-slate-500">ready</span>
              </p>
              <Progress value={f.readiness * 100} className="my-3" aria-hidden />
              <dl className="grid grid-cols-2 gap-y-1 text-xs text-slate-600">
                <dt>Requirements met</dt>
                <dd className="text-right">
                  {f.met_requirements} / {f.covered_requirements}
                </dd>
                <dt>Controls answered</dt>
                <dd className="text-right">
                  {f.assessed_controls} / {f.total_controls}
                </dd>
                <dt>Framework coverage</dt>
                <dd className="text-right">
                  {f.covered_requirements} of {f.requirements} requirements
                </dd>
              </dl>
            </li>
          ))}
        </ul>
      </main>
    </div>
  );
}
