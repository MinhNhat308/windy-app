"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Activity,
  ArrowLeft,
  CheckCircle2,
  Cpu,
  Flame,
  Loader2,
  MapPin,
  Play,
  RotateCcw,
  Skull,
  Square,
  Swords,
  Target,
  Terminal,
  Timer,
  TriangleAlert,
  Zap,
} from "lucide-react";
import { toast } from "sonner";
import Image from "next/image";

import { api, type ThaiScan } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

const LOG_MAX = 240;

const STATE_LABEL: Record<string, string> = {
  nhanQ1: "Nhận nhiệm vụ",
  nhanQ2: "Nhận nhiệm vụ (2)",
  danhBoss1: "Đang diệt boss",
  danhBoss2: "Đang diệt boss (2)",
  boQ1: "Bỏ nhiệm vụ",
  boQ2: "Bỏ nhiệm vụ (2)",
  doiKeysangacc2: "Đổi acc 2",
  doiKeysangacc1: "Đổi acc 1",
};

export function ThaiPanel() {
  const [title, setTitle] = useState("windy");
  const [scan, setScan] = useState<ThaiScan | null>(null);
  const [scanAt, setScanAt] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const logRef = useRef<HTMLDivElement | null>(null);

  const doScan = useCallback(async () => {
    try {
      const res = await api.thaiScan(title);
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
  const cycles = bot?.cycles ?? 0;
  const loops = bot?.loops ?? 0;
  const errors = bot?.errors ?? 0;

  async function start() {
    setBusy(true);
    try {
      const res = await api.thaiStart(title);
      toast.success(res.detail || "Đã chạy Auto Thái Cổ");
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
      await api.thaiStop();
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
            : "Chờ lệnh";

  const stateText = bot?.state ? STATE_LABEL[bot.state] ?? bot.state : "Chưa bắt đầu";

  const steps = [
    { key: "nhanQ", label: "Nhận Q", icon: CheckCircle2 },
    { key: "danhBoss", label: "Diệt boss", icon: Swords },
    { key: "boQ", label: "Bỏ Q", icon: RotateCcw },
  ];
  const activeStep =
    bot?.state?.startsWith("nhan")
      ? 0
      : bot?.state?.startsWith("danh")
        ? 1
        : bot?.state?.startsWith("bo")
          ? 2
          : -1;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      {/* HERO */}
      <section className="panel-shell relative overflow-hidden">
        <div className="absolute inset-0 bg-[radial-gradient(circle_at_18%_20%,hsl(var(--glow)/0.28),transparent_50%),radial-gradient(circle_at_92%_120%,hsl(var(--cyan)/0.22),transparent_45%)]" />
        <div className="relative flex flex-col items-stretch gap-0 md:flex-row">
          <div className="flex-1 p-6 md:p-7">
            <Link
              href="/auto"
              className="mb-3 inline-flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground transition-colors hover:text-foreground"
            >
              <ArrowLeft className="size-3.5" /> Auto
            </Link>
            <div className="flex items-center gap-2">
              <span className="flex size-9 items-center justify-center rounded-xl bg-primary/15 text-primary ring-1 ring-primary/25">
                <Flame className="size-5" />
              </span>
              <h1 className="text-3xl font-semibold tracking-tight">Auto Thái Cổ</h1>
            </div>
            <p className="mt-2 max-w-xl text-sm text-muted-foreground">
              Thánh Ước Địa · Thái Cổ Ma Thần — tự động nhận nhiệm vụ, diệt boss,
              nhận thưởng, bỏ nhiệm vụ và lặp. Chạy nền, không chiếm chuột.
            </p>

            <div className="mt-5 flex flex-wrap items-center gap-2">
              <span
                className={cn(
                  "chip !cursor-default",
                  bot?.status === "running" && "chip-active",
                  bot?.status === "error" && "border-destructive/40 text-destructive"
                )}
              >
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
              <span className="chip !cursor-default">
                <Target className="size-3.5 text-primary" />
                {stateText}
              </span>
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
              {scan?.map_id != null ? (
                <span className="chip !cursor-default">
                  <MapPin className="size-3.5 text-primary" /> map {scan.map_id}
                </span>
              ) : null}
            </div>
          </div>

          {/* Boss portrait */}
          <div className="relative hidden w-[240px] shrink-0 overflow-hidden md:block">
            <div className="absolute inset-0 bg-gradient-to-l from-transparent to-black/10" />
            <Image
              src="/thai/boss.png"
              alt="Thái Cổ Ma Thần"
              width={220}
              height={246}
              className="absolute bottom-0 right-3 h-[210px] w-auto object-contain drop-shadow-[0_10px_30px_rgba(0,0,0,0.5)]"
              priority
            />
            <div className="absolute bottom-2 right-3 rounded-full bg-black/40 px-2 py-0.5 font-mono text-[10px] uppercase tracking-[0.18em] text-white/80 backdrop-blur">
              Boss
            </div>
          </div>
        </div>
      </section>

      <div className="grid gap-4 lg:grid-cols-[360px_1fr]">
        <aside className="flex flex-col gap-4">
          {/* SCAN */}
          <section className="panel-shell p-5">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.2em] text-primary">
                <Cpu className="size-3.5" /> Quét cửa sổ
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
                {apiOk === null ? "API…" : apiOk ? "live" : "down"}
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
                    {scan && !scan.connected ? "Chưa thấy cửa sổ game." : "Đang quét…"}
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

          {/* CONTROLS */}
          <section className="panel-shell p-5">
            <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.2em] text-muted-foreground">
              <Zap className="size-3.5 text-primary" /> Điều khiển
            </div>
            <div className="mt-4 grid gap-3">
              <Button
                size="lg"
                className="h-12 w-full cursor-pointer rounded-xl text-base shadow-[0_0_32px_hsl(var(--glow)/0.35)]"
                disabled={busy || running || !scan?.connected}
                onClick={() => void start()}
              >
                {busy && !running ? <Loader2 className="animate-spin" /> : <Play />}
                Bắt đầu
              </Button>
              <Button
                size="lg"
                variant="destructive"
                className="h-12 w-full cursor-pointer rounded-xl text-base"
                disabled={busy || !running}
                onClick={() => void stop()}
              >
                {busy && running ? <Loader2 className="animate-spin" /> : <Square />}
                Dừng
              </Button>
            </div>

            <div className="mt-5 grid grid-cols-3 gap-2">
              <Stat icon={RotateCcw} label="Vòng" value={cycles} tone="primary" />
              <Stat icon={Swords} label="Boss" value={loops} tone="cyan" />
              <Stat icon={errors > 0 ? TriangleAlert : Skull} label="Lỗi" value={errors} tone={errors > 0 ? "destructive" : "muted"} />
            </div>

            <div className="mt-3 flex items-center justify-between rounded-xl border border-border/50 bg-background/40 px-3 py-2 font-mono text-xs">
              <span className="flex items-center gap-1.5 text-muted-foreground">
                <Timer className="size-3.5" /> Vòng trước
              </span>
              <span className="text-primary">
                {bot?.last_total ? `${bot.last_total.toFixed(1)}s` : "—"}
              </span>
            </div>

            {bot?.error ? (
              <p className="mt-3 text-xs text-destructive">{bot.error}</p>
            ) : null}
          </section>

          {/* LOOP FLOW */}
          <section className="panel-shell p-5">
            <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.2em] text-muted-foreground">
              <RotateCcw className="size-3.5 text-primary" /> Chu trình
            </div>
            <div className="mt-4 flex items-center justify-between gap-1">
              {steps.map((s, i) => {
                const Icon = s.icon;
                const active = activeStep === i;
                const done = activeStep > i;
                return (
                  <div key={s.key} className="flex flex-1 items-center gap-1">
                    <div className="flex flex-col items-center gap-1.5">
                      <span
                        className={cn(
                          "flex size-10 items-center justify-center rounded-xl border transition-all",
                          active
                            ? "border-primary/60 bg-primary/15 text-primary shadow-[0_0_18px_hsl(var(--glow)/0.35)]"
                            : done
                              ? "border-primary/30 bg-primary/10 text-primary/80"
                              : "border-border/50 bg-background/40 text-muted-foreground"
                        )}
                      >
                        <Icon className="size-4" />
                      </span>
                      <span
                        className={cn(
                          "text-center text-[10px] font-medium",
                          active ? "text-primary" : "text-muted-foreground"
                        )}
                      >
                        {s.label}
                      </span>
                    </div>
                    {i < steps.length - 1 ? (
                      <div
                        className={cn(
                          "mb-4 h-px flex-1",
                          activeStep > i ? "bg-primary/50" : "bg-border/60"
                        )}
                      />
                    ) : null}
                  </div>
                );
              })}
            </div>
            <div className="mt-1 text-center font-mono text-[10px] text-muted-foreground/70">
              ↻ lặp vô hạn
            </div>
          </section>
        </aside>

        {/* LOG */}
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
              <div className="relative flex h-full flex-col items-center justify-center gap-4 text-sm text-muted-foreground">
                <Image
                  src="/thai/boss.png"
                  alt=""
                  aria-hidden
                  width={260}
                  height={290}
                  className="pointer-events-none absolute bottom-0 right-0 h-[70%] w-auto object-contain opacity-[0.07] grayscale"
                />
                <div className="relative flex size-16 items-center justify-center rounded-2xl bg-primary/10 text-primary ring-1 ring-primary/20">
                  <Swords className="size-7" />
                </div>
                <div className="relative text-center">
                  <div className="font-medium text-foreground">Chưa có log</div>
                  <div className="mt-1 text-xs">
                    Bấm &ldquo;Bắt đầu&rdquo; để chạy chu trình.
                  </div>
                </div>
              </div>
            )}
          </div>
        </section>
      </div>
    </div>
  );
}

function Stat({
  icon: Icon,
  label,
  value,
  tone,
}: {
  icon: typeof Swords;
  label: string;
  value: number;
  tone: "primary" | "cyan" | "destructive" | "muted";
}) {
  const toneCls =
    tone === "primary"
      ? "text-primary"
      : tone === "cyan"
        ? "text-[hsl(var(--cyan))]"
        : tone === "destructive"
          ? "text-destructive"
          : "text-muted-foreground";
  return (
    <div className="rounded-xl border border-border/50 bg-background/40 p-3 text-center">
      <div className="flex items-center justify-center gap-1 font-mono text-[10px] uppercase tracking-[0.18em] text-muted-foreground">
        <Icon className={cn("size-3", toneCls)} />
        {label}
      </div>
      <div className={cn("hud-readout mt-1 text-2xl font-semibold", toneCls)}>
        {value}
      </div>
    </div>
  );
}
