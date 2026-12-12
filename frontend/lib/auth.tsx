"use client";

/**
 * Sign-in through Clerk when NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY is set; otherwise demo mode.
 *
 * In demo mode there is no sign-in: each browser gets a random demo session id (kept in
 * localStorage) and sends it as X-Demo-Session. An API started with DEMO_MODE=1 gives every
 * session its own workspace, so visitors of a public demo do not see each other's data.
 * Pages import these names from here instead of from @clerk/nextjs.
 */
import * as Clerk from "@clerk/nextjs";
import Link from "next/link";
import type { ReactNode } from "react";

import { DEMO_MODE } from "@/lib/config";

export { DEMO_MODE };

const SESSION_KEY = "cyberai-demo-session";

/** This browser's demo session id (created on first use). Empty outside the browser. */
export function demoSession(): string {
  if (typeof window === "undefined") return "";
  let id = window.localStorage.getItem(SESSION_KEY);
  if (!id) {
    id = crypto.randomUUID();
    window.localStorage.setItem(SESSION_KEY, id);
  }
  return id;
}

/** Switch this browser to a new, empty demo workspace (documents, answers and history start over). */
export function startFreshWorkspace(): void {
  window.localStorage.setItem(SESSION_KEY, crypto.randomUUID());
}

/** Headers that identify the caller: the Clerk token, or the demo session in demo mode. */
export function authHeaders(token: string | null | undefined): Record<string, string> {
  if (token) return { Authorization: `Bearer ${token}` };
  return DEMO_MODE ? { "X-Demo-Session": demoSession() } : {};
}

const demoUser = {
  id: "demo",
  firstName: "Demo",
  lastName: "user",
  fullName: "Demo user",
  primaryEmailAddress: { emailAddress: "demo@example.com" },
};

function Show({ children }: { children?: ReactNode }) {
  return <>{children}</>;
}

function Hide() {
  return null;
}

export function DemoUserButton() {
  return (
    <span
      title="Demo mode: no sign-in. Data is kept per browser and may be reset."
      className="inline-flex items-center rounded-full border border-amber-400 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800"
    >
      Demo
    </span>
  );
}

const DEMO_STEPS = [
  { href: "/documents", title: "Upload a policy", text: "Or load the sample policies (fictional companies) with one click." },
  { href: "/assessment", title: "Draft the assessment", text: "Answers drafted from your documents, each with its source passage." },
  { href: "/coverage", title: "See coverage and risk", text: "Domain coverage, gaps, and expected loss by scenario." },
];

function DemoSignIn() {
  return (
    <div className="mx-auto w-full max-w-md rounded-xl border border-slate-200 bg-white/90 p-6 shadow-lg backdrop-blur">
      <p className="text-xs font-semibold uppercase tracking-wide text-blue-700">Live demo, no sign-in</p>
      <h2 className="mt-1 text-xl font-bold text-slate-900">Start here</h2>
      <ol className="mt-4 space-y-3">
        {DEMO_STEPS.map((step, i) => (
          <li key={step.href}>
            <Link href={step.href} className="flex gap-3 rounded-lg p-2 hover:bg-blue-50">
              <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-blue-600 text-sm font-bold text-white">
                {i + 1}
              </span>
              <span>
                <span className="block font-semibold text-slate-900">{step.title}</span>
                <span className="block text-sm text-slate-600">{step.text}</span>
              </span>
            </Link>
          </li>
        ))}
      </ol>
      <Link
        href="/documents"
        className="mt-5 block rounded-lg bg-blue-600 px-4 py-2.5 text-center font-semibold text-white hover:bg-blue-700"
      >
        Open the app
      </Link>
      <p className="mt-3 text-xs text-slate-500">
        Each browser gets its own workspace. Demo data is temporary: do not upload confidential documents.
      </p>
    </div>
  );
}

// Module constants, so the hooks return the same objects on every render (a new getToken each
// render would rebuild the API client in lib/api.ts and re-run every effect that depends on it).
const demoUserState = { isLoaded: true, isSignedIn: true, user: demoUser } as unknown as ReturnType<typeof Clerk.useUser>;
const demoAuthState = {
  isLoaded: true,
  isSignedIn: true,
  userId: "demo",
  orgId: null,
  getToken: async () => null,
} as unknown as ReturnType<typeof Clerk.useAuth>;

function useDemoUser() {
  return demoUserState;
}

function useDemoAuth() {
  return demoAuthState;
}

export const SignedIn = DEMO_MODE ? Show : Clerk.SignedIn;
export const SignedOut = DEMO_MODE ? Hide : Clerk.SignedOut;
export const SignInButton = DEMO_MODE ? Show : Clerk.SignInButton;
export const UserButton = DEMO_MODE ? DemoUserButton : Clerk.UserButton;
export const SignIn = DEMO_MODE ? DemoSignIn : Clerk.SignIn;
export const SignUp = DEMO_MODE ? DemoSignIn : Clerk.SignUp;
export const useUser = DEMO_MODE ? useDemoUser : Clerk.useUser;
export const useAuth = DEMO_MODE ? useDemoAuth : Clerk.useAuth;
