"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowUpRight, Loader2, Radar, RefreshCw, Swords, Train, Wheat } from "lucide-react";
import { toast } from "sonner";

import { api } from "@/lib/api";
import { cn } from "@/lib/utils";

type Tool = {
  id: string;
  title: string;
  desc: string;
  icon: typeof Swords;
  span: string;
  tone: string;
  route?: string;
};

const TOOLS: Tool[] = [
  {
    id: "autoCua",
    title: "Auto Treo Cua",
    desc: "Thành Phố Chìm · treo cua tự động",
    icon: Radar,
    span: "md:col-span-2 md:row-span-2",
    tone: "from-primary/25 via-transparent to-cyan-400/20",
    route: "/auto/cua",
  },
  {
    id: "autoKs",
    title: "Auto KS",
    desc: "Kill-steal / support module",
    icon: Swords,
    span: "md:col-span-1",
    tone: "from-emerald-500/25 via-transparent to-cyan-400/20",
  },
  {
    id: "autoThaiCo",
    title: "Auto Thái Cổ",
    desc: "Thánh Ước Địa · farm boss",
    icon: Wheat,
    span: "md:col-span-1",
    tone: "from-lime-400/20 to-transparent",
    route: "/auto/thai",
  },
  {
    id: "autoTrain",
    title: "Auto Train",
    desc: "Train route",
    icon: Train,
    span: "md:col-span-1",
    tone: "from-sky-400/20 to-transparent",
  },
  {
    id: "resetAuto",
    title: "Reset Auto",
    desc: "Clear config",
    icon: RefreshCw,
    span: "md:col-span-1",
    tone: "from-amber-400/15 to-transparent",
  },
  {
    id: "update",
    title: "Cập Nhật",
    desc: "Check new build",
    icon: ArrowUpRight,
    span: "md:col-span-2",
    tone: "from-teal-400/20 to-transparent",
  },
];

export function AutoPanel() {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);

  async function launch(id: string) {
    setBusy(id);
    try {
      const res = await api.launchTool(id);
      toast.success(res.detail || "Đã mở tool");
    } catch (e) {
      toast.error("Không mở được", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="grid auto-rows-[minmax(140px,auto)] gap-3 md:grid-cols-3 md:grid-rows-3">
      {TOOLS.map((t) => {
        const Icon = t.icon;
        const loading = busy === t.id;
        return (
          <button
            key={t.id}
            type="button"
            disabled={busy !== null}
            onClick={() => {
              if (t.route) {
                router.push(t.route);
                return;
              }
              void launch(t.id);
            }}
            className={cn(
              "panel-shell group relative cursor-pointer overflow-hidden p-5 text-left transition-all duration-200 hover:-translate-y-0.5 hover:shadow-[0_16px_40px_hsl(var(--glow)/0.18)] disabled:opacity-60",
              t.span
            )}
          >
            <div
              className={cn(
                "pointer-events-none absolute inset-0 bg-gradient-to-br opacity-90",
                t.tone
              )}
            />
            <div className="relative flex h-full flex-col justify-between gap-4">
              <div className="flex items-start justify-between">
                <div className="flex size-11 items-center justify-center rounded-2xl bg-primary/15 text-primary ring-1 ring-primary/25">
                  {loading ? <Loader2 className="size-5 animate-spin" /> : <Icon className="size-5" />}
                </div>
                <span className="font-mono text-[10px] uppercase tracking-[0.2em] text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100">
                  {t.route ? "open" : "launch"}
                </span>
              </div>
              <div>
                <div className="text-xl font-semibold tracking-tight">{t.title}</div>
                <p className="mt-1 text-sm text-muted-foreground">{t.desc}</p>
              </div>
            </div>
          </button>
        );
      })}
    </div>
  );
}
