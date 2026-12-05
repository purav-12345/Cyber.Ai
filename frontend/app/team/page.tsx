"use client";

import { useCallback, useEffect, useState } from "react";
import { UserButton, useUser } from "@clerk/nextjs";
import { isAxiosError } from "axios";

import { Button } from "@/components/ui/button";
import { useApi } from "@/lib/api";

type Member = { user_id: string; name: string; role: string };
type Task = {
  id: number;
  control_id: string;
  question: string;
  domain: string;
  assignee: string;
  due: string | null;
  note: string | null;
  status: "open" | "overdue" | "done";
};
type Metrics = {
  answered_controls: number;
  people: number;
  assigned_controls: number;
  assignments_open: number;
  assignments_overdue: number;
  assignment_hours_to_answer_median: number | null;
};

const ROLES = ["owner", "admin", "contributor", "viewer"];
const DOMAINS = [
  "authentication",
  "identity_and_access_management",
  "network_security",
  "data_security",
  "security_monitoring_and_logging",
  "vulnerability_management",
  "incident_response",
  "disaster_recovery_and_business_continuity",
  "physical_security",
  "compliance",
  "application_security",
  "cloud_security",
];
const STATUS_STYLE: Record<string, string> = {
  open: "bg-slate-100 text-slate-700",
  overdue: "bg-red-100 text-red-800",
  done: "bg-emerald-100 text-emerald-800",
};

function errorText(e: unknown): string {
  const detail = isAxiosError(e) ? e.response?.data?.detail : null;
  return typeof detail === "string"
    ? detail
    : "Something went wrong. Please try again.";
}

function label(domain: string): string {
  const s = domain.replaceAll("_", " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export default function TeamPage() {
  const api = useApi();
  const { user } = useUser();
  const [me, setMe] = useState<Member | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [reminders, setReminders] = useState<Task[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [assignee, setAssignee] = useState("");
  const [domain, setDomain] = useState(DOMAINS[0]);
  const [due, setDue] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    Promise.all([
      api.get<Member[]>("/team/members"),
      api.get<Task[]>("/team/assignments"),
      api.get<Task[]>("/team/reminders"),
      api.get<Metrics>("/team/metrics"),
    ])
      .then(([m, t, r, x]) => {
        setMembers(m.data);
        setTasks(t.data);
        setReminders(r.data);
        setMetrics(x.data);
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api]);

  useEffect(() => {
    api
      .post<Member>("/team/join", { name: user?.fullName ?? undefined })
      .then((r) => {
        setMe(r.data);
        load();
      })
      .catch((e: unknown) => setError(errorText(e)));
  }, [api, load, user?.fullName]);

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      load();
    } catch (e) {
      setError(errorText(e));
    }
  }

  const manager = me?.role === "owner" || me?.role === "admin";
  const names = Object.fromEntries(members.map((m) => [m.user_id, m.name]));

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="flex items-center justify-between border-b bg-white px-6 py-4">
        <h1 className="text-xl font-semibold">Team and assignments</h1>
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

        {reminders.length > 0 && (
          <section className="rounded-lg border border-amber-300 bg-amber-50 p-4 text-sm">
            <h2 className="mb-1 font-medium">Your questions due soon</h2>
            <ul className="space-y-0.5">
              {reminders.map((t) => (
                <li key={t.id}>
                  <span className="font-mono text-xs">{t.control_id}</span>{" "}
                  {t.question} — due {t.due}
                  {t.status === "overdue" && (
                    <span className="ml-1 font-medium text-red-700">
                      (overdue)
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}

        {metrics && (
          <dl className="grid gap-3 rounded-lg border bg-white p-5 text-sm sm:grid-cols-4">
            <div>
              <dt className="text-slate-500">People answering</dt>
              <dd className="text-lg font-semibold">{metrics.people}</dd>
            </div>
            <div>
              <dt className="text-slate-500">Questions answered</dt>
              <dd className="text-lg font-semibold">
                {metrics.answered_controls}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Open assignments</dt>
              <dd className="text-lg font-semibold">
                {metrics.assignments_open}
                {metrics.assignments_overdue > 0 &&
                  ` (${metrics.assignments_overdue} overdue)`}
              </dd>
            </div>
            <div>
              <dt className="text-slate-500">Median time to answer</dt>
              <dd className="text-lg font-semibold">
                {metrics.assignment_hours_to_answer_median === null
                  ? "–"
                  : `${metrics.assignment_hours_to_answer_median} h`}
              </dd>
            </div>
          </dl>
        )}

        <div className="grid gap-6 md:grid-cols-[2fr_3fr]">
          <section className="space-y-3 rounded-lg border bg-white p-5">
            <h2 className="font-medium">Members</h2>
            <p className="text-xs text-slate-500">
              Everyone in your organisation joins when they open this page.
            </p>
            <ul className="divide-y text-sm">
              {members.map((m) => (
                <li
                  key={m.user_id}
                  className="flex items-center justify-between py-2"
                >
                  <span>
                    {m.name}
                    {m.user_id === me?.user_id && (
                      <span className="ml-1 text-xs text-slate-500">(you)</span>
                    )}
                  </span>
                  {manager ? (
                    <select
                      aria-label={`Role of ${m.name}`}
                      className="rounded border px-1 text-xs"
                      value={m.role}
                      onChange={(e) =>
                        run(() =>
                          api.put(`/team/members/${m.user_id}`, {
                            role: e.target.value,
                          }),
                        )
                      }
                    >
                      {ROLES.map((r) => (
                        <option key={r}>{r}</option>
                      ))}
                    </select>
                  ) : (
                    <span className="text-xs text-slate-500">{m.role}</span>
                  )}
                </li>
              ))}
            </ul>
          </section>

          <section className="space-y-3 rounded-lg border bg-white p-5">
            <h2 className="font-medium">Assignments</h2>
            {manager && (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <select
                  aria-label="Assign to"
                  className="rounded border px-2 py-1"
                  value={assignee}
                  onChange={(e) => setAssignee(e.target.value)}
                >
                  <option value="" disabled>
                    Assign to…
                  </option>
                  {members
                    .filter((m) => m.role !== "viewer")
                    .map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.name}
                      </option>
                    ))}
                </select>
                <select
                  aria-label="Domain"
                  className="rounded border px-2 py-1"
                  value={domain}
                  onChange={(e) => setDomain(e.target.value)}
                >
                  {DOMAINS.map((d) => (
                    <option key={d} value={d}>
                      {label(d)}
                    </option>
                  ))}
                </select>
                <input
                  type="date"
                  aria-label="Due date"
                  className="rounded border px-2 py-1"
                  value={due}
                  onChange={(e) => setDue(e.target.value)}
                />
                <Button
                  size="sm"
                  disabled={!assignee}
                  onClick={() =>
                    run(() =>
                      api.post("/team/assignments", {
                        assignee,
                        domain,
                        due: due || undefined,
                      }),
                    )
                  }
                >
                  Assign domain
                </Button>
              </div>
            )}
            {tasks.length === 0 ? (
              <p className="text-sm text-slate-600">No open assignments.</p>
            ) : (
              <ul className="divide-y text-sm">
                {tasks.map((t) => (
                  <li key={t.id} className="flex items-start gap-2 py-2">
                    <span
                      className={`rounded px-1.5 py-0.5 text-xs ${STATUS_STYLE[t.status]}`}
                    >
                      {t.status}
                    </span>
                    <span className="flex-1">
                      <span className="font-mono text-xs text-slate-500">
                        {t.control_id}
                      </span>{" "}
                      {t.question}
                      <span className="block text-xs text-slate-500">
                        {names[t.assignee] ?? t.assignee}
                        {t.due && ` · due ${t.due}`}
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
