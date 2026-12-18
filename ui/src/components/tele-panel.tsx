"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Crosshair, Loader2, MapPin, Search } from "lucide-react";
import { toast } from "sonner";

import { api, type GameStatus, type NpcRow } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";

export function TelePanel() {
  const [query, setQuery] = useState("");
  const [mapFilter, setMapFilter] = useState("all");
  const [maps, setMaps] = useState<string[]>([]);
  const [npcs, setNpcs] = useState<NpcRow[]>([]);
  const [selected, setSelected] = useState<NpcRow | null>(null);
  const [windows, setWindows] = useState<{ hwnd: number; title: string }[]>([]);
  const [title, setTitle] = useState("windy");
  const [status, setStatus] = useState<GameStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [forceLeave, setForceLeave] = useState(true);
  const [apiOk, setApiOk] = useState<boolean | null>(null);
  const [lastMs, setLastMs] = useState<number | null>(null);

  const refreshLists = useCallback(async () => {
    try {
      await api.health();
      setApiOk(true);
    } catch {
      setApiOk(false);
      return;
    }
    const [w, n] = await Promise.all([
      api.windows(),
      api.npcs(query, mapFilter === "all" ? "" : mapFilter),
    ]);
    setWindows(w.windows);
    setNpcs(n.npcs);
    setMaps(n.maps);
  }, [query, mapFilter]);

  const refreshStatus = useCallback(async () => {
    try {
      setStatus(await api.status(title));
    } catch {
      setStatus({ connected: false });
    }
  }, [title]);

  useEffect(() => {
    void refreshLists();
  }, [refreshLists]);

  useEffect(() => {
    void refreshStatus();
    const t = setInterval(() => void refreshStatus(), 2500);
    return () => clearInterval(t);
  }, [refreshStatus]);

  const canTele = useMemo(
    () => !!selected?.has_click && apiOk && !busy,
    [selected, apiOk, busy]
  );

  async function onTele() {
    if (!selected) return;
    setBusy(true);
    try {
      const res = await api.teleNpc({
        npc: selected.npc,
        map: selected.map,
        title,
        force_leave: forceLeave,
      });
      const ms = Number(res.result?.ms ?? 0);
      setLastMs(ms);
      toast.success(`Tele ${selected.npc}`, {
        description: `${selected.map} · ${selected.x},${selected.y} · ${ms}ms`,
      });
      await refreshStatus();
    } catch (e) {
      toast.error("Tele thất bại", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
      <section className="panel-shell flex min-h-0 flex-col overflow-hidden">
        <div className="flex flex-wrap items-center gap-3 border-b border-border/40 p-4">
          <div className="min-w-0 flex-1">
            <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-primary">
              Target browser
            </div>
            <div className="mt-0.5 text-sm text-muted-foreground">
              {npcs.length} NPC · map filter + search
            </div>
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

        <div className="grid gap-3 border-b border-border/40 p-4 sm:grid-cols-2">
          <div className="relative">
            <Search className="absolute left-3 top-2.5 size-4 text-muted-foreground" />
            <Input
              className="h-10 rounded-xl border-0 bg-background/50 pl-9"
              placeholder="Edward, Cammy…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <Select value={mapFilter} onValueChange={setMapFilter}>
            <SelectTrigger className="h-10 rounded-xl border-0 bg-background/50">
              <SelectValue placeholder="Tất cả map" />
            </SelectTrigger>
            <SelectContent className="panel-shell">
              <SelectItem value="all">Tất cả map</SelectItem>
              {maps.map((m) => (
                <SelectItem key={m} value={m}>
                  {m}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="max-h-[56vh] flex-1 overflow-y-auto p-2">
          {npcs.length === 0 ? (
            <div className="px-3 py-10 text-center text-sm text-muted-foreground">
              Không có NPC — kiểm tra API / filter.
            </div>
          ) : (
            npcs.map((row) => {
              const active =
                selected?.npc === row.npc && selected?.map === row.map;
              return (
                <button
                  key={`${row.map}:${row.npc}`}
                  type="button"
                  onClick={() => setSelected(row)}
                  className={cn(
                    "row-hit flex w-full cursor-pointer items-center gap-3 rounded-xl px-3 py-3 text-left transition-colors hover:bg-foreground/[0.03]",
                    active && "row-hit-active"
                  )}
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">{row.npc}</div>
                    <div className="mt-0.5 flex items-center gap-1 truncate text-xs text-muted-foreground">
                      <MapPin className="size-3 shrink-0 text-primary" />
                      {row.map}
                    </div>
                  </div>
                  <div className="font-mono text-sm tabular-nums text-muted-foreground">
                    {row.x}
                    <span className="mx-0.5 text-primary/70">,</span>
                    {row.y}
                  </div>
                </button>
              );
            })
          )}
        </div>
      </section>

      <aside className="flex flex-col gap-4">
        <section className="panel-shell relative overflow-hidden p-5">
          <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_80%_0%,hsl(var(--glow)/0.25),transparent_45%)]" />
          <div className="relative">
            <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-primary">
              Lock-on
            </div>
            {selected ? (
              <>
                <h2 className="mt-2 text-2xl font-semibold tracking-tight">
                  {selected.npc}
                </h2>
                <p className="mt-1 text-sm text-muted-foreground">{selected.map}</p>
                <div className="mt-5 rounded-2xl border border-primary/25 bg-primary/10 px-4 py-5 text-center">
                  <div className="font-mono text-[10px] uppercase tracking-[0.25em] text-primary/80">
                    coords
                  </div>
                  <div className="hud-readout mt-1 text-4xl font-semibold text-primary">
                    {selected.x}
                    <span className="mx-1 text-foreground/40">·</span>
                    {selected.y}
                  </div>
                </div>
              </>
            ) : (
              <p className="mt-4 text-sm text-muted-foreground">
                Chọn NPC bên trái để lock tọa độ.
              </p>
            )}

            <div className="mt-5 space-y-3">
              <Select value={title} onValueChange={setTitle}>
                <SelectTrigger className="h-10 rounded-xl border-0 bg-background/50">
                  <SelectValue placeholder="Cửa sổ game" />
                </SelectTrigger>
                <SelectContent className="panel-shell">
                  <SelectItem value="windy">windy</SelectItem>
                  {windows.map((w) => (
                    <SelectItem key={w.hwnd} value={w.title}>
                      {w.title}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>

              <label className="flex cursor-pointer items-center gap-2 text-sm text-muted-foreground">
                <Checkbox
                  checked={forceLeave}
                  onCheckedChange={(v) => setForceLeave(!!v)}
                />
                Force leave nếu cùng map
              </label>

              <Button
                size="lg"
                className="h-12 w-full cursor-pointer rounded-xl text-base shadow-[0_0_32px_hsl(var(--glow)/0.35)]"
                disabled={!canTele}
                onClick={() => void onTele()}
              >
                {busy ? <Loader2 className="animate-spin" /> : <Crosshair />}
                Tele ngay
              </Button>
              {lastMs != null ? (
                <p className="text-center font-mono text-xs text-muted-foreground">
                  last <span className="text-primary">{lastMs}ms</span>
                </p>
              ) : null}
            </div>
          </div>
        </section>

        <section className="panel-shell p-5">
          <div className="flex items-center justify-between">
            <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-muted-foreground">
              Live feed
            </div>
            <span className="relative flex size-2">
              <span
                className={cn(
                  "absolute inline-flex size-full rounded-full opacity-70",
                  status?.connected ? "animate-ping bg-primary" : "bg-muted-foreground"
                )}
              />
              <span
                className={cn(
                  "relative inline-flex size-2 rounded-full",
                  status?.connected ? "bg-primary" : "bg-muted-foreground"
                )}
              />
            </span>
          </div>
          {status?.connected ? (
            <div className="mt-4 space-y-1 font-mono text-sm">
              <div className="truncate">{status.title}</div>
              <div className="text-muted-foreground">map_id {status.map_id ?? "—"}</div>
              <div className="hud-readout pt-1 text-2xl text-primary">
                {status.x ?? "—"} · {status.y ?? "—"}
              </div>
            </div>
          ) : (
            <p className="mt-3 text-sm text-muted-foreground">Chưa bắt cửa sổ game.</p>
          )}
        </section>
      </aside>
    </div>
  );
}
