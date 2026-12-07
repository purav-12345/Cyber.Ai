"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronDown, Shield } from "lucide-react";

import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { cn } from "@/lib/utils";

// The main flow, in the order a first-time user would follow it.
export const PRIMARY_LINKS = [
  { href: "/documents", label: "Documents" },
  { href: "/assessment", label: "Assessment" },
  { href: "/coverage", label: "Coverage" },
  { href: "/risk", label: "Risk" },
  { href: "/plan", label: "Plan" },
  { href: "/reports", label: "Reports" },
  { href: "/chat", label: "Chat" },
];

export const MORE_LINKS = [
  { href: "/dashboard", label: "Cyber Bot" },
  { href: "/readiness", label: "Compliance readiness" },
  { href: "/threats", label: "Attack techniques" },
  { href: "/intel", label: "Threat intel" },
  { href: "/vendors", label: "Vendor risk" },
  { href: "/history", label: "Progress and benchmarks" },
  { href: "/review", label: "Review AI grades" },
  { href: "/verification", label: "Verify answers" },
  { href: "/policies", label: "Policy generator" },
  { href: "/team", label: "Team" },
];

// Pages that have their own navigation or must stand alone.
const HIDDEN_ON = ["/", "/sign-in", "/sign-up", "/landing-page", "/vendor-portal"];

export default function AppNav() {
  const pathname = usePathname() || "/";
  if (HIDDEN_ON.some((p) => (p === "/" ? pathname === "/" : pathname.startsWith(p)))) return null;
  const moreActive = MORE_LINKS.some((l) => pathname.startsWith(l.href));

  return (
    <nav aria-label="Main" className="sticky top-0 z-40 border-b border-slate-800 bg-slate-900 text-slate-100">
      <div className="mx-auto flex h-12 max-w-7xl items-center gap-1 overflow-x-auto px-4">
        <Link href="/" className="mr-4 flex shrink-0 items-center gap-2 font-bold text-white">
          <Shield className="h-5 w-5 text-blue-400" aria-hidden />
          Cyber.AI
        </Link>
        {PRIMARY_LINKS.map((l) => (
          <Link
            key={l.href}
            href={l.href}
            aria-current={pathname.startsWith(l.href) ? "page" : undefined}
            className={cn(
              "shrink-0 rounded-md px-3 py-1.5 text-sm hover:bg-slate-700",
              pathname.startsWith(l.href) && "bg-slate-700 font-semibold text-white",
            )}
          >
            {l.label}
          </Link>
        ))}
        <DropdownMenu>
          <DropdownMenuTrigger
            className={cn(
              "flex shrink-0 items-center gap-1 rounded-md px-3 py-1.5 text-sm hover:bg-slate-700",
              moreActive && "bg-slate-700 font-semibold text-white",
            )}
          >
            More <ChevronDown className="h-4 w-4" aria-hidden />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start">
            {MORE_LINKS.map((l) => (
              <DropdownMenuItem key={l.href} asChild>
                <Link href={l.href}>{l.label}</Link>
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </nav>
  );
}
