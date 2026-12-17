"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowLeft,
  Loader2,
  MapPin,
  Play,
  Radar,
  Square,
  Terminal,
} from "lucide-react";
import { toast } from "sonner";

import { api, type CuaScan } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const LOG_MAX = 240;

export function CuaPanel() {
  const [title, setTitle] = useState("windy");
  const [scan, setScan] = useState<CuaScan | null>(null);
  const [scanAt, setScanAt] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const logRef = useRef<HTMLDivElement | null>(null);

  const doScan = useCallback(async () => {
    try {
      const res = await api.cuaScan(title);
      setScan(res);
      setApiOk(true);
      setScanAt(Date.now());
    } catch {
      setApiOk(false);
    }
  }, [title]);

  useEffect(() => {
    void doScan();
    const t = setInterval(() => void doScan(), 1500);
    return () => clearInterval(t);
  }, [doScan]);

  useEffect(() => {
    const el = logRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [scan?.bot.log]);

  const bot = scan?.bot;
  const running = !!bot?.running;

  async function start() {
    setBusy(true);
    try {
      const res = await api.cuaStart(title);
      toast.success(res.detail || "Đã chạy Auto Treo Cua");
      await doScan();
    } catch (e) {
      toast.error("Không chạy được", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(false);
    }
  }

  async function stop() {
    setBusy(true);
    try {
      await api.cuaStop();
      toast.success("Đã gửi lệnh dừng");
      await doScan();
    } catch (e) {
      toast.error("Không dừng được", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(false);
    }
  }

  const statusLabel =
    bot?.status === "running"
      ? "Đang chạy"
      : bot?.status === "stopping"
        ? "Đang dừng…"
        : bot?.status === "error"
          ? "Lỗi"
          : bot?.status === "done"
            ? "Đã xong"
            : "Chờ";

  const statusTone =
    bot?.status === "running"
      ? "chip chip-active"
      : bot?.status === "error"
        ? "chip border-destructive/40 text-destructive"
        : "chip";

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <section className="panel-shell relative overflow-hidden p-5">
        <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_85%_0%,hsl(var(--glow)/0.22),transparent_45%)]" />
        <div className="relative flex flex-wrap items-start justify-between gap-4">
          <div>
            <Link
              href="/auto"
              className="mb-2 inline-flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
            >
              <ArrowLeft className="size-3.5" /> Auto
            </Link>
            <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
              <Radar className="size-6 text-primary" /> Auto Treo Cua
            </h1>
            <p className="mt-1 max-w-xl text-sm text-muted-foreground">
              Thành Phố Chìm · Gia Tộc Mê Muội → nhận nhiệm vụ → diệt Sinh Vật
              Hải Dương → bỏ nhiệm vụ → lặp. Chạy nền, không chiếm chuột.
            </p>
          </div>

          <span className={cn(statusTone, "!cursor-default")}>
            <span
              className={cn(
                "size-1.5 rounded-full",
                bot?.status === "running"
                  ? "animate-pulse bg-primary"
                  : bot?.status === "error"
                    ? "bg-destructive"
                    : "bg-muted-foreground"
              )}
            />
            {statusLabel}
          </span>
        </div>
      </section>

      <div className="grid gap-4 lg:grid-cols-[360px_1fr]">
        <aside className="flex flex-col gap-4">
          <section className="panel-shell p-5">
            <div className="flex items-center justify-between">
              <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-primary">
                Quét cửa sổ
              </div>
              <span
                className={cn(
                  "chip !cursor-default",
                  apiOk === true && "chip-active",
                  apiOk === false && "border-destructive/40 text-destructive"
                )}
              >
                <span
                  className={cn(
                    "size-1.5 rounded-full",
                    apiOk === true
                      ? "bg-primary"
                      : apiOk === false
                        ? "bg-destructive"
                        : "bg-muted-foreground"
                  )}
                />
                {apiOk === null ? "API…" : apiOk ? "API live" : "API down"}
              </span>
            </div>

            <div className="mt-4 space-y-3">
              <label className="block text-xs text-muted-foreground">
                Tên cửa sổ game
              </label>
              <Input
                className="h-10 rounded-xl border-0 bg-background/50"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="windy"
              />

              <div className="rounded-2xl border border-border/50 bg-background/40 p-4">
                {scan?.connected ? (
                  <div className="space-y-2 font-mono text-sm">
                    <div className="flex items-center gap-2 truncate">
                      <Activity className="size-3.5 shrink-0 text-primary" />
                      <span className="truncate">{scan.title}</span>
                    </div>
                    <div className="text-xs text-muted-foreground">
                      hwnd {scan.hwnd} · pid {scan.pid}
                    </div>
                    <div className="text-xs text-muted-foreground">
                      map_id {scan.map_id ?? "—"}
                    </div>
                    <div className="hud-readout pt-1 text-2xl text-primary">
                      {scan.x ?? "—"} · {scan.y ?? "—"}
                    </div>
                    {scan.error ? (
                      <div className="text-xs text-destructive">{scan.error}</div>
                    ) : null}
                  </div>
                ) : (
                  <div className="flex items-center gap-2 text-sm text-muted-foreground">
                    <MapPin className="size-4" />
                    {scan && !scan.connected
                      ? "Chưa thấy cửa sổ game."
                      : "Đang quét…"}
                  </div>
                )}
                {scanAt ? (
                  <div className="mt-2 text-[10px] uppercase tracking-[0.2em] text-muted-foreground/70">
                    cập nhật {new Date(scanAt).toLocaleTimeString()}
                  </div>
                ) : null}
              </div>
            </div>
          </section>

          <section className="panel-shell p-5">
            <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-muted-foreground">
              Điều khiển
            </div>
            <div className="mt-4 grid gap-3">
              <Button
                size="lg"
                className="h-12 w-full cursor-pointer rounded-xl text-base shadow-[0_0_32px_hsl(var(--glow)/0.35)]"
                disabled={busy || running || !scan?.connected}
                onClick={() => void start()}
              >
                {busy && !running ? (
                  <Loader2 className="animate-spin" />
                ) : (
                  <Play />
                )}
                Bắt đầu
              </Button>
              <Button
                size="lg"
                variant="destructive"
                className="h-12 w-full cursor-pointer rounded-xl text-base"
                disabled={busy || !running}
                onClick={() => void stop()}
              >
                {busy && running ? (
                  <Loader2 className="animate-spin" />
                ) : (
                  <Square />
                )}
                Dừng
              </Button>
            </div>

            <div className="mt-5 grid grid-cols-2 gap-3">
              <div className="rounded-xl border border-border/50 bg-background/40 p-3 text-center">
                <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-muted-foreground">
                  Vòng
                </div>
                <div className="hud-readout mt-1 text-2xl font-semibold text-primary">
                  {bot?.cycles ?? 0}
                </div>
              </div>
              <div className="rounded-xl border border-border/50 bg-background/40 p-3 text-center">
                <div className="font-mono text-[10px] uppercase tracking-[0.2em] text-muted-foreground">
                  Vòng gần nhất
                </div>
                <div className="hud-readout mt-1 text-2xl font-semibold">
                  {bot?.last_total ? `${bot.last_total.toFixed(1)}s` : "—"}
                </div>
              </div>
            </div>

            {bot?.error ? (
              <p className="mt-3 text-xs text-destructive">{bot.error}</p>
            ) : null}
          </section>
        </aside>

        <section className="panel-shell flex min-h-[420px] flex-col overflow-hidden">
          <div className="flex items-center gap-2 border-b border-border/40 p-4">
            <Terminal className="size-4 text-primary" />
            <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-primary">
              Nhật ký bot
            </div>
            <span className="ml-auto font-mono text-[11px] text-muted-foreground">
              {bot?.log.length ?? 0} dòng
            </span>
          </div>
          <div
            ref={logRef}
            className="min-h-0 flex-1 overflow-y-auto bg-background/60 p-4"
          >
            {bot?.log.length ? (
              <pre className="whitespace-pre-wrap break-words font-mono text-[12px] leading-relaxed text-muted-foreground">
                {bot.log.slice(-LOG_MAX).join("\n")}
              </pre>
            ) : (
              <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
                Chưa có log. Bấm “Bắt đầu” để chạy.
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
