"use client";

import { useCallback, useEffect, useState } from "react";
import { Cloud, Loader2, Play, Square } from "lucide-react";
import { toast } from "sonner";

import { api, type FarmMap, type FarmState, type LootMap, type MaTamRow } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";

// Common farm materials, one tap to rank the maps that drop them.
const LOOT_PRESETS = ["Gỗ", "Vải", "Kim cương", "Đá", "Da", "Ngọc", "Cá", "Nấm", "Sừng", "Túi Nước"];

export function FarmPanel() {
  const [farm, setFarm] = useState<FarmState | null>(null);
  const [farmBusy, setFarmBusy] = useState(false);
  const [farmMaps, setFarmMaps] = useState<FarmMap[]>([]);
  const [selectedMaps, setSelectedMaps] = useState<string[]>([]);
  const [farmMinutes, setFarmMinutes] = useState("30");
  const [farmForever, setFarmForever] = useState(false);
  const [suggesting, setSuggesting] = useState(false);
  const [lootQuery, setLootQuery] = useState("");
  const [lootMaps, setLootMaps] = useState<LootMap[] | null>(null);
  const [lootLoading, setLootLoading] = useState(false);
  const [mapFilter, setMapFilter] = useState("");
  const [matamQuery, setMatamQuery] = useState("");
  const [matamRows, setMatamRows] = useState<MaTamRow[] | null>(null);
  const [matamLoading, setMatamLoading] = useState(false);

  const pollFarm = useCallback(async () => {
    try {
      setFarm(await api.farmStatus());
    } catch {
      /* offline */
    }
  }, []);

  useEffect(() => {
    void pollFarm();
    void (async () => {
      try {
        const res = await api.farmMaps();
        setFarmMaps(res.maps);
        setSelectedMaps((cur) => (cur.length ? cur : res.maps.slice(0, 5).map((m) => m.name)));
      } catch {
        /* offline */
      }
    })();
    const id = setInterval(() => void pollFarm(), 1500);
    return () => clearInterval(id);
  }, [pollFarm]);

  function toggleMap(name: string) {
    setSelectedMaps((cur) =>
      cur.includes(name) ? cur.filter((n) => n !== name) : [...cur, name]
    );
  }

  async function suggestByLevel() {
    setSuggesting(true);
    try {
      const res = await api.farmSuggest("windy");
      if (!res.maps.length) {
        toast.error(`Không có map hợp level ${res.level}`);
        return;
      }
      const names = res.maps.map((m) => m.name);
      setSelectedMaps(names);
      toast.success(`Level ${res.level}: chọn ${names.length} map (quái ~${Math.round(res.maps[0].avg_lv)})`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    } finally {
      setSuggesting(false);
    }
  }

  async function searchLoot(query?: string) {
    const q = query ?? lootQuery;
    setLootLoading(true);
    try {
      const res = await api.farmLoot(q, "windy");
      setLootMaps(res.maps);
      if (!res.maps.length) toast.info("Không có map nào drop tài nguyên này");
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    } finally {
      setLootLoading(false);
    }
  }

  async function searchMatam(q?: string) {
    const query = q ?? matamQuery;
    setMatamLoading(true);
    try {
      const res = await api.farmMatam(query);
      setMatamRows(res.rows);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    } finally {
      setMatamLoading(false);
    }
  }

  async function toggleFarm() {
    setFarmBusy(true);
    try {
      if (farm?.running) {
        await api.farmStop();
        toast.success("Đã dừng Auto Farm");
      } else {
        if (!selectedMaps.length) {
          toast.error("Chọn ít nhất 1 map");
          return;
        }
        const minutes = farmForever ? 0 : Number(farmMinutes) || 30;
        const res = await api.farmStart({
          title: "windy",
          maps: selectedMaps,
          duration_min: minutes,
          forever: farmForever,
        });
        toast.success(res.detail || "Auto Farm đang chạy");
      }
      await pollFarm();
    } catch (e) {
      toast.error("Không thực hiện được", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setFarmBusy(false);
    }
  }

  const running = !!farm?.running;
  const filtered = farmMaps.filter((m) =>
    mapFilter.trim() ? m.name.toLowerCase().includes(mapFilter.trim().toLowerCase()) : true
  );

  return (
    <div className="flex flex-col gap-4">
      <div
        className={cn(
          "panel-shell relative overflow-hidden p-5",
          running ? "ring-1 ring-emerald-400/40" : ""
        )}
      >
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-xl font-semibold tracking-tight">Auto Farm</div>
            <p className="mt-0.5 text-sm text-muted-foreground">
              {running
                ? `Đang farm ${farm?.current_map || "…"} · ${farm?.fights ?? 0} trận · +${(farm?.total_exp ?? 0).toLocaleString()} exp · giữ ${farm?.turns_held ?? "?"} lượt`
                : "Đi bộ gặp quái → auto đánh (giữ lượt). Chỉ 3 map trời mới bay."}
            </p>
          </div>
          <Button
            onClick={() => void toggleFarm()}
            disabled={farmBusy}
            className={cn(
              running
                ? "bg-red-500/15 text-red-400 ring-1 ring-red-500/30 hover:bg-red-500/25"
                : "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30 hover:bg-emerald-500/25"
            )}
          >
            {farmBusy ? <Loader2 className="size-4 animate-spin" /> : running ? <Square className="size-4" /> : <Play className="size-4" />}
            {running ? "Dừng farm" : "Bắt đầu farm"}
          </Button>
        </div>
      </div>

      <div className="panel-shell p-5">
        <Tabs defaultValue="maps">
          <TabsList className="mb-4 grid w-full grid-cols-3">
            <TabsTrigger value="maps">Chọn map ({selectedMaps.length})</TabsTrigger>
            <TabsTrigger value="loot">Tài nguyên</TabsTrigger>
            <TabsTrigger value="matam">Ma Tâm</TabsTrigger>
          </TabsList>

          <TabsContent value="maps" className="mt-0">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <Input
                className="h-8 w-56 text-sm"
                placeholder="tìm map…"
                value={mapFilter}
                onChange={(e) => setMapFilter(e.target.value)}
              />
              <Button size="sm" variant="secondary" onClick={() => setSelectedMaps(farmMaps.map((m) => m.name))}>
                Chọn hết
              </Button>
              <Button size="sm" variant="secondary" onClick={() => setSelectedMaps([])}>
                Bỏ hết
              </Button>
              <Button size="sm" onClick={() => void suggestByLevel()} disabled={suggesting}>
                {suggesting ? <Loader2 className="size-3.5 animate-spin" /> : null}
                Gợi ý theo level
              </Button>
            </div>
            <div className="flex max-h-[44vh] flex-wrap gap-1.5 overflow-y-auto">
              {filtered.map((m) => (
                <button
                  key={m.name}
                  type="button"
                  onClick={() => toggleMap(m.name)}
                  className={cn(
                    "rounded-lg px-3 py-1.5 text-xs ring-1 transition-colors",
                    selectedMaps.includes(m.name)
                      ? "bg-amber-500/20 text-amber-200 ring-amber-500/40"
                      : "bg-secondary/40 text-muted-foreground ring-border hover:bg-secondary/70"
                  )}
                  title={`${m.name} · quái lv ${m.mon_min_lv ?? "?"}-${m.mon_max_lv ?? "?"}${m.flyable ? " · bay được" : ""}`}
                >
                  {m.fly ? <Cloud className="mb-0.5 mr-1 inline size-3" /> : null}
                  {m.name}
                  {m.mon_avg_lv ? <span className="opacity-60"> {Math.round(m.mon_avg_lv)}</span> : null}
                </button>
              ))}
            </div>
          </TabsContent>

          <TabsContent value="loot" className="mt-0">
            <div className="mb-2 flex flex-wrap gap-1.5">
              {LOOT_PRESETS.map((r) => (
                <button
                  key={r}
                  type="button"
                  onClick={() => { setLootQuery(r); void searchLoot(r); }}
                  className="rounded-lg bg-secondary/50 px-2.5 py-1 text-xs text-muted-foreground ring-1 ring-border/60 transition-colors hover:bg-secondary hover:text-foreground"
                >
                  {r}
                </button>
              ))}
            </div>
            <div className="mb-3 flex items-center gap-2">
              <Input
                className="h-9 w-64"
                placeholder="gỗ, vải, kim cương…"
                value={lootQuery}
                onChange={(e) => setLootQuery(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") void searchLoot(); }}
              />
              <Button size="sm" onClick={() => void searchLoot()} disabled={lootLoading}>
                {lootLoading ? <Loader2 className="size-3.5 animate-spin" /> : null}
                Xem
              </Button>
            </div>
            {lootMaps && lootMaps.length > 0 ? (
              <div className="max-h-[44vh] overflow-y-auto rounded-lg bg-secondary/30 p-3">
                <table className="w-full text-sm">
                  <thead className="text-muted-foreground">
                    <tr>
                      <th className="text-left font-normal">Map</th>
                      <th className="text-right font-normal">Loại</th>
                      <th className="pl-2 text-left font-normal">Top drop</th>
                      <th className="text-right font-normal">%</th>
                      <th className="text-right font-normal">Lv</th>
                      <th />
                    </tr>
                  </thead>
                  <tbody>
                    {lootMaps.map((m) => (
                      <tr key={m.id} className="border-t border-border/40">
                        <td className="py-1">{m.fly ? <Cloud className="mr-1 inline size-3" /> : null}{m.name}</td>
                        <td className="text-right">{m.item_kinds}</td>
                        <td className="pl-2">{m.top_item}</td>
                        <td className="text-right">{m.top_pct}%</td>
                        <td className="text-right">{m.avg_lv ? Math.round(m.avg_lv) : "?"}</td>
                        <td className="text-right">
                          <button
                            type="button"
                            onClick={() => { setSelectedMaps([m.name]); toast.success(`Đã chọn ${m.name}`); }}
                            className="text-teal-300 underline"
                          >
                            chọn
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="rounded-lg bg-secondary/30 p-4 text-center text-sm text-muted-foreground">
                Gõ tên tài nguyên rồi bấm Xem — sẽ xếp map nào rơi nhiều nhất.
              </p>
            )}
          </TabsContent>

          <TabsContent value="matam" className="mt-0">
            <div className="mb-3 flex items-center gap-2">
              <Input
                className="h-9 w-64"
                placeholder="tên Ma Tâm, quái hoặc map…"
                value={matamQuery}
                onChange={(e) => setMatamQuery(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter") void searchMatam(); }}
              />
              <Button size="sm" onClick={() => void searchMatam()} disabled={matamLoading}>
                {matamLoading ? <Loader2 className="size-3.5 animate-spin" /> : null}
                Tìm
              </Button>
            </div>
            {matamRows && matamRows.length > 0 ? (
              <div className="max-h-[44vh] overflow-y-auto rounded-lg bg-secondary/30 p-3">
                <table className="w-full text-sm">
                  <thead className="text-muted-foreground">
                    <tr>
                      <th className="text-left font-normal">Ma Tâm</th>
                      <th className="text-left font-normal">Quái rơi</th>
                      <th className="text-left font-normal">Map</th>
                    </tr>
                  </thead>
                  <tbody>
                    {matamRows.map((r) => (
                      <tr key={r.creature} className="border-t border-border/40 align-top">
                        <td className="py-1 font-medium">{r.sample_heart}</td>
                        <td>{r.creature}</td>
                        <td className="text-muted-foreground">{r.maps.join(", ") || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : matamRows && matamRows.length === 0 ? (
              <p className="rounded-lg bg-secondary/30 p-4 text-center text-sm text-muted-foreground">
                Không có con quái nào khớp.
              </p>
            ) : (
              <p className="rounded-lg bg-secondary/30 p-4 text-center text-sm text-muted-foreground">
                Gõ tên Ma Tâm (vd &quot;Kim Cang Thạch&quot;), tên quái, hoặc map — sẽ ra con quái rơi nó và ở map nào.
              </p>
            )}
          </TabsContent>
        </Tabs>

        <div className="mt-4 flex flex-wrap items-center gap-4 border-t border-border/60 pt-4 text-sm">
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={farmForever}
              onChange={(e) => setFarmForever(e.target.checked)}
            />
            Vĩnh viễn (tự tắt khi xong)
          </label>
          <label className={cn("flex items-center gap-2", farmForever && "opacity-50")}>
            <span className="text-muted-foreground">Thời gian (phút):</span>
            <Input
              className="h-8 w-20"
              disabled={farmForever}
              value={farmMinutes}
              onChange={(e) => setFarmMinutes(e.target.value)}
            />
          </label>
        </div>
      </div>

      {farm?.log && farm.log.length > 0 && (
        <div className="panel-shell max-h-56 overflow-y-auto p-4 font-mono text-xs leading-relaxed text-muted-foreground">
          {farm.log.slice(-40).map((l, i) => (
            <div key={i}>{l}</div>
          ))}
        </div>
      )}
    </div>
  );
}
