"use client";

import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ArrowUpRight,
  Infinity as InfinityIcon,
  Loader2,
  Lock,
  Radar,
  RefreshCw,
  Square,
  Swords,
  Train,
  Wheat,
} from "lucide-react";
import { toast } from "sonner";

import { api, type VoHanState } from "@/lib/api";
import { ClientPanel } from "@/components/client-panel";
import { cn } from "@/lib/utils";

type Tool = {
  id: string;
  title: string;
  desc: string;
  icon: typeof Swords;
  route?: string;
};

const TOOLS: Tool[] = [
  {
    id: "autoFarm",
    title: "Auto Farm",
    desc: "Đi map · gặp quái · giữ lượt",
    icon: Swords,
    route: "/auto/farm",
  },
  {
    id: "autoCua",
    title: "Auto Treo Cua",
    desc: "Thành Phố Chìm · treo cua",
    icon: Radar,
    route: "/auto/cua",
  },
  {
    id: "autoThaiCo",
    title: "Auto Thái Cổ",
    desc: "Thánh Ước Địa · farm boss",
    icon: Wheat,
    route: "/auto/thai",
  },
  {
    id: "autoKs",
    title: "Auto KS",
    desc: "Kill-steal / support",
    icon: Swords,
  },
  {
    id: "autoTrain",
    title: "Auto Train",
    desc: "Train route",
    icon: Train,
  },
  {
    id: "resetAuto",
    title: "Reset Auto",
    desc: "Clear config",
    icon: RefreshCw,
  },
  {
    id: "update",
    title: "Cập Nhật",
    desc: "Tải bản mới, tự cài",
    icon: ArrowUpRight,
    route: "/auto/update",
  },
];

export function AutoPanel() {
  const router = useRouter();
  const [busy, setBusy] = useState<string | null>(null);
  const [vohan, setVohan] = useState<VoHanState | null>(null);
  const [vohanBusy, setVohanBusy] = useState(false);

  const pollVohan = useCallback(async () => {
    try {
      setVohan(await api.vohanStatus());
    } catch {
      /* offline */
    }
  }, []);

  useEffect(() => {
    void pollVohan();
    const id = setInterval(() => void pollVohan(), 1500);
    return () => clearInterval(id);
  }, [pollVohan]);

  async function toggleVohan() {
    setVohanBusy(true);
    try {
      if (vohan?.running) {
        await api.vohanStop();
        toast.success("Đã dừng Auto Vô Hạn");
      } else {
        const res = await api.vohanStart("windy", 150);
        toast.success(res.detail || "Auto Vô Hạn đang chạy");
      }
      await pollVohan();
    } catch (e) {
      toast.error("Không thực hiện được", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setVohanBusy(false);
    }
  }

  const running = !!vohan?.running;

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
    <div className="flex flex-col gap-4">
      <ClientPanel />

      <div
        className={cn(
          "panel-shell relative flex flex-wrap items-center justify-between gap-4 overflow-hidden p-5",
          running ? "ring-1 ring-emerald-400/40" : ""
        )}
      >
        <div className="flex items-center gap-4">
          <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/15 text-primary ring-1 ring-primary/25">
            <InfinityIcon className="size-6" />
          </div>
          <div>
            <div className="text-xl font-semibold tracking-tight">Auto Vô Hạn</div>
            <p className="mt-0.5 text-sm text-muted-foreground">
              {running
                ? `Đang giữ ${vohan?.value ?? "?"} lượt · ghi đè ${vohan?.rewrites ?? 0} lần`
                : "Giữ lượt tự đánh — bật Auto trong game rồi bấm nút"}
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void toggleVohan()}
          disabled={vohanBusy}
          className={cn(
            "inline-flex items-center gap-2 rounded-xl px-5 py-3 text-sm font-semibold transition-colors disabled:opacity-60",
            running
              ? "bg-red-500/15 text-red-400 ring-1 ring-red-500/30 hover:bg-red-500/25"
              : "bg-emerald-500/15 text-emerald-400 ring-1 ring-emerald-500/30 hover:bg-emerald-500/25"
          )}
        >
          {vohanBusy ? <Loader2 className="size-4 animate-spin" /> : running ? <Square className="size-4" /> : <Lock className="size-4" />}
          {running ? "Dừng" : "Bật"}
        </button>
      </div>

      <div>
        <div className="mb-2 px-1 font-mono text-[11px] uppercase tracking-[0.2em] text-muted-foreground">
          Modules
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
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
                className="panel-shell group relative flex items-center gap-3 overflow-hidden p-4 text-left transition-all duration-200 hover:-translate-y-0.5 disabled:opacity-60"
              >
                <div className="flex size-11 shrink-0 items-center justify-center rounded-xl bg-primary/15 text-primary ring-1 ring-primary/25">
                  {loading ? <Loader2 className="size-5 animate-spin" /> : <Icon className="size-5" />}
                </div>
                <div className="min-w-0 flex-1">
                  <div className="truncate font-semibold tracking-tight">{t.title}</div>
                  <div className="truncate text-xs text-muted-foreground">{t.desc}</div>
                </div>
                <ArrowUpRight className="size-4 shrink-0 text-muted-foreground opacity-0 transition-opacity group-hover:opacity-100" />
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
