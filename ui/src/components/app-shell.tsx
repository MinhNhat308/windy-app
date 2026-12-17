"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { CalendarCheck, Crosshair, Gamepad2, LayoutDashboard, Wind } from "lucide-react";

import { ModeToggle } from "@/components/mode-toggle";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Main", hint: "Accounts", icon: LayoutDashboard },
  { href: "/auto", label: "Auto", hint: "Modules", icon: Gamepad2 },
  { href: "/daily", label: "Q Ngày", hint: "", icon: CalendarCheck },
  { href: "/tele", label: "Tele", hint: "NPC sticky", icon: Crosshair },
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

  return (
    <div className="relative min-h-svh overflow-x-hidden">
      <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden>
        <div className="orb orb-a" />
        <div className="orb orb-b" />
        <div className="orb orb-c" />
        <div className="grid-fade" />
      </div>

      <div className="relative z-10 mx-auto flex min-h-svh w-full max-w-[1400px] flex-col px-4 pb-8 pt-4 md:px-6 md:pt-5">
        <header className="panel-shell mb-5 flex flex-col gap-4 p-3 sm:flex-row sm:items-center sm:gap-5 sm:p-3.5">
          <Link href="/" className="group flex shrink-0 items-center gap-3 cursor-pointer">
            <div className="relative flex size-11 items-center justify-center rounded-2xl bg-primary text-primary-foreground shadow-[0_0_28px_hsl(var(--glow)/0.45)] transition-transform duration-200 group-hover:scale-[1.03]">
              <Wind className="size-5" />
              <span className="absolute -right-0.5 -top-0.5 size-2.5 rounded-full bg-sky-400 ring-2 ring-background" />
            </div>
            <div className="leading-none">
              <div className="font-mono text-[11px] uppercase tracking-[0.22em] text-primary">
                Windy
              </div>
              <div className="mt-1 text-lg font-semibold tracking-tight">VPT Ops</div>
            </div>
          </Link>

          <nav className="flex flex-1 justify-center">
            <div className="nav-rail flex w-full max-w-md items-center gap-1 p-1 sm:w-auto">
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
                      "nav-pill flex flex-1 cursor-pointer items-center justify-center gap-2 rounded-xl px-3 py-2.5 text-sm transition-all duration-200 sm:flex-none sm:px-4",
                      active
                        ? "nav-pill-active text-primary-foreground"
                        : "text-muted-foreground hover:bg-foreground/5 hover:text-foreground"
                    )}
                  >
                    <item.icon className="size-4 shrink-0" />
                    <span className="font-medium">{item.label}</span>
                     {item.hint && (
                       <span className="hidden font-mono text-[10px] opacity-70 lg:inline">
                         {item.hint}
                       </span>
                     )}
                  </Link>
                );
              })}
            </div>
          </nav>

          <div className="flex items-center justify-between gap-3 sm:justify-end">
            <div className="hidden text-right leading-tight md:block">
              <div className="text-sm font-semibold tracking-tight">{title}</div>
              {description ? (
                <div className="text-xs text-muted-foreground">{description}</div>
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

        <main className="flex min-h-0 flex-1 flex-col">{children}</main>
      </div>
    </div>
  );
}
