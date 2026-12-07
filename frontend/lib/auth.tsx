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

function DemoSignIn() {
  return (
    <div className="mx-auto max-w-md p-8 text-center">
      <p className="mb-4">This is a demo: no sign-in is needed.</p>
      <Link href="/dashboard" className="underline">
        Go to the dashboard
      </Link>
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
