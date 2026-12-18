"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { ArrowLeft, CalendarCheck, Crosshair, Gamepad2, LayoutDashboard, Wind } from "lucide-react";

import { ModeToggle } from "@/components/mode-toggle";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Main", icon: LayoutDashboard },
  { href: "/auto", label: "Auto", icon: Gamepad2 },
  { href: "/daily", label: "Q Ngày", icon: CalendarCheck },
  { href: "/tele", label: "Tele", icon: Crosshair },
] as const;

export function AppShell({
  title,
  description,
  children,
}: {
  title: string;
  description?: string;
  children: React.ReactNode;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const [version, setVersion] = useState("");
  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then((d) => setVersion(String(d.version || "")))
      .catch(() => {});
  }, []);
  // A sub-page is any route below the four top-level tabs (e.g. /auto/farm).
  const isSubPage = pathname.split("/").filter(Boolean).length > 1;

  return (
    <div className="relative flex h-svh w-full flex-col overflow-hidden">
      <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
        <div className="orb orb-a" />
        <div className="orb orb-b" />
        <div className="orb orb-c" />
        <div className="grid-fade" />
      </div>

      <div className="relative z-10 flex h-full w-full flex-col overflow-y-auto px-3 pb-4 pt-3 md:px-4">
        <header className="panel-shell sticky top-2 z-30 mb-3 flex items-center gap-3 overflow-hidden p-2.5 sm:gap-4 sm:p-3">
          {isSubPage && (
            <button
              type="button"
              onClick={() => router.back()}
              title="Quay lại"
              className="flex size-9 shrink-0 items-center justify-center rounded-xl bg-secondary text-muted-foreground ring-1 ring-border transition-colors hover:bg-secondary/70 hover:text-foreground"
            >
              <ArrowLeft className="size-4" />
            </button>
          )}
          <Link href="/" className="group flex shrink-0 items-center gap-2.5 cursor-pointer">
            <div className="relative flex size-9 items-center justify-center rounded-xl bg-primary text-primary-foreground shadow-[0_0_24px_hsl(var(--glow)/0.45)] transition-transform duration-200 group-hover:scale-[1.03]">
              <Wind className="size-4.5" />
              <span className="absolute -right-0.5 -top-0.5 size-2 rounded-full bg-sky-400 ring-2 ring-background" />
            </div>
            <div className="hidden leading-none sm:block">
              <div className="font-mono text-[10px] uppercase tracking-[0.22em] text-primary">Windy</div>
              <div className="mt-0.5 flex items-center gap-1.5 text-base font-semibold tracking-tight">
                VPT Ops
                <span className="rounded bg-secondary px-1.5 py-0.5 font-mono text-[10px] font-medium text-muted-foreground">
                  v{version}
                </span>
              </div>
            </div>
          </Link>

          <nav className="flex min-w-0 flex-1 justify-center">
            <div className="nav-rail flex max-w-full items-center gap-0.5 overflow-x-auto p-0.5">
              {NAV.map((item) => {
                const active =
                  item.href === "/"
                    ? pathname === "/"
                    : pathname.startsWith(item.href);
                return (
                  <Link
                    key={item.href}
                    href={item.href}
                    className={cn(
                      "nav-pill flex shrink-0 cursor-pointer items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 py-2 text-sm transition-all duration-200 sm:px-3.5",
                      active
                        ? "nav-pill-active text-primary-foreground"
                        : "text-muted-foreground hover:bg-foreground/5 hover:text-foreground"
                    )}
                  >
                    <item.icon className="size-4 shrink-0" />
                    <span className="font-medium">{item.label}</span>
                  </Link>
                );
              })}
            </div>
          </nav>

          <div className="flex shrink-0 items-center gap-2">
            <div className="hidden text-right leading-tight xl:block">
              <div className="text-sm font-semibold tracking-tight">{title}</div>
              {description ? (
                <div className="max-w-[16rem] truncate text-xs text-muted-foreground">{description}</div>
              ) : null}
            </div>
            <ModeToggle />
          </div>
        </header>

        <div className="mb-4 flex items-end justify-between gap-3 md:hidden">
          <div>
            <h1 className="text-xl font-semibold tracking-tight">{title}</h1>
            {description ? (
              <p className="text-sm text-muted-foreground">{description}</p>
            ) : null}
          </div>
        </div>

        <main className="flex min-h-0 w-full min-w-0 flex-1 flex-col">{children}</main>
      </div>
    </div>
  );
}
