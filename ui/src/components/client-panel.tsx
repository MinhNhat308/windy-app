"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Cable,
  Ghost,
  Loader2,
  MapPin,
  Plane,
  RotateCw,
  Waypoints,
} from "lucide-react";
import { toast } from "sonner";

import { api, type ClientInfo } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

type WindowRow = { hwnd: number; title: string };

export function ClientPanel() {
  const [windows, setWindows] = useState<WindowRow[]>([]);
  const [title, setTitle] = useState("");
  const [info, setInfo] = useState<ClientInfo | null>(null);
  const [busy, setBusy] = useState(false);
  const [teleX, setTeleX] = useState("");
  const [teleY, setTeleY] = useState("");
  const [bugFly, setBugFly] = useState(false);

  const loadWindows = useCallback(async () => {
    try {
      const res = await api.windows();
      // Keep Flash game windows; the app's own webview is titled "Windy - VPT".
      const flash = res.windows.filter(
        (w) =>
          (w as { cls?: string }).cls === "ShockwaveFlash" ||
          (w.title && !w.title.includes("Windy - VPT"))
      );
      setWindows(flash);
      if (!title && flash.length) setTitle(flash[0].title);
    } catch (e) {
      toast.error("Không lấy được danh sách cửa sổ",
        { description: e instanceof Error ? e.message : String(e) });
    }
  }, [title]);

  const refreshInfo = useCallback(async (t: string) => {
    if (!t) return;
    try {
      setInfo(await api.clientInfo(t));
    } catch (e) {
      setInfo({ connected: false, error: e instanceof Error ? e.message : String(e) });
    }
  }, []);

  useEffect(() => {
    void loadWindows();
  }, [loadWindows]);

  useEffect(() => {
    void refreshInfo(title);
    if (!title) return;
    const id = setInterval(() => void refreshInfo(title), 2000);
    return () => clearInterval(id);
  }, [title, refreshInfo]);

  async function connect() {
    setBusy(true);
    try {
      await refreshInfo(title);
      toast.success("Đã kết nối cửa sổ");
    } finally {
      setBusy(false);
    }
  }

  async function doTeleport() {
    const x = Number(teleX);
    const y = Number(teleY);
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      toast.error("Toạ độ không hợp lệ");
      return;
    }
    try {
      const res = await api.clientTeleport(title, x, y);
      if (res.ok) toast.success(`Đã đi đến (${res.x}, ${res.y})`);
      else toast.error(res.error || "Đi đến thất bại");
      void refreshInfo(title);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  async function toggleFly(fly: boolean) {
    try {
      const res = await api.clientFly(title, fly);
      if (res.ok) toast.success(fly ? "Đã bật bay" : "Đã hạ cánh");
      else toast.error(res.error || "Lỗi");
      void refreshInfo(title);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  async function toggleBugFly() {
    const next = !bugFly;
    try {
      const res = await api.clientBugFly(title, next);
      if (res.ok) {
        setBugFly(!!res.enabled);
        toast.success(next ? "Bug bay BẬT — đi xuyên vật cản" : "Bug bay TẮT");
      } else {
        toast.error(res.error || "Lỗi");
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="panel-shell p-5">
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <span className="text-sm font-semibold text-primary">List Flash</span>
        <select
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="h-9 rounded-lg border border-border bg-background px-3 text-sm"
        >
          {windows.length === 0 && <option value="">(không có cửa sổ)</option>}
          {windows.map((w) => (
            <option key={w.hwnd} value={w.title}>
              {w.title} | 0x{w.hwnd.toString(16).toUpperCase()}
            </option>
          ))}
        </select>
        <Button size="sm" onClick={() => void connect()} disabled={busy || !title}>
          {busy ? <Loader2 className="size-4 animate-spin" /> : <Cable className="size-4" />}
          <span className="ml-1">Connected</span>
        </Button>
        <Button size="sm" variant="secondary" onClick={() => void loadWindows()}>
          <RotateCw className="size-4" />
          <span className="ml-1">Reload</span>
        </Button>
      </div>

      <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat label="Class" value={info?.title ?? info?.cls} />
        <Stat label="Level" value={info?.level ?? "—"} accent />
        <Stat label="Map" value={info?.map ?? "—"} />
        <Stat label="Vị trí" value={info?.x != null && info?.y != null ? `${Math.round(info.x)}, ${Math.round(info.y)}` : "—"} mono />
        <Stat label="Bay / Đất" value={info?.flying ?? "—"} />
        <Stat label="FPS" value={info?.fps ?? "—"} />
        <Stat label="PID" value={info?.pid ?? "—"} mono />
        <Stat label="HWND" value={info?.hwnd ?? "—"} mono />
      </div>

      <div className="flex flex-wrap items-end gap-3 border-t border-border pt-4">
        <div className="flex items-center gap-2">
          <span className="text-sm text-muted-foreground">X</span>
          <Input className="h-9 w-24" value={teleX} onChange={(e) => setTeleX(e.target.value)} />
          <span className="text-sm text-muted-foreground">Y</span>
          <Input className="h-9 w-24" value={teleY} onChange={(e) => setTeleY(e.target.value)} />
          <Button size="sm" onClick={() => void doTeleport()} disabled={!info?.connected}>
            <Waypoints className="size-4" />
            <span className="ml-1">Đi đến</span>
          </Button>
        </div>
        <div className="ml-auto flex gap-2">
          <Button size="sm" variant="secondary" onClick={() => void toggleFly(true)} disabled={!info?.connected}>
            <Plane className="size-4" />
            <span className="ml-1">Bay</span>
          </Button>
          <Button size="sm" variant="secondary" onClick={() => void toggleFly(false)} disabled={!info?.connected}>
            <MapPin className="size-4" />
            <span className="ml-1">Hạ cánh</span>
          </Button>
          <Button
            size="sm"
            variant={bugFly ? "default" : "secondary"}
            onClick={() => void toggleBugFly()}
            disabled={!info?.connected}
            className={cn(bugFly && "ring-1 ring-emerald-400/50")}
          >
            <Ghost className="size-4" />
            <span className="ml-1">Bug bay {bugFly ? "ON" : "OFF"}</span>
          </Button>
        </div>
      </div>
    </div>
  );
}

function Stat({
  label,
  value,
  accent,
  mono,
}: {
  label: string;
  value: React.ReactNode;
  accent?: boolean;
  mono?: boolean;
}) {
  const empty = value === "—" || value === null || value === undefined;
  return (
    <div className="rounded-xl bg-background/40 px-3 py-2 ring-1 ring-border/50">
      <div className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
        {label}
      </div>
      <div
        className={cn(
          "mt-0.5 truncate text-sm font-semibold tabular-nums",
          accent && !empty ? "text-primary" : "",
          mono && "font-mono text-[13px]",
          empty ? "text-muted-foreground" : ""
        )}
      >
        {value}
      </div>
    </div>
  );
}
