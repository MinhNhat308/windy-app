"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Loader2, Plus, Save, Trash2, Play, Users } from "lucide-react";
import { toast } from "sonner";

import { api, type Account } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { cn } from "@/lib/utils";

export function AccountsPanel() {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [groups, setGroups] = useState<string[]>(["All"]);
  const [group, setGroup] = useState("All");
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.accounts();
      setAccounts(data.accounts);
      setGroups(["All", ...data.groups.filter(Boolean), "No Group"]);
    } catch (e) {
      toast.error("Không đọc được account", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const filtered = useMemo(() => {
    if (group === "All") return accounts.map((a, i) => ({ ...a, _i: i }));
    if (group === "No Group")
      return accounts
        .map((a, i) => ({ ...a, _i: i }))
        .filter((a) => !a.group);
    return accounts
      .map((a, i) => ({ ...a, _i: i }))
      .filter((a) => a.group === group);
  }, [accounts, group]);

  function updateRow(index: number, patch: Partial<Account>) {
    setAccounts((prev) =>
      prev.map((a, i) => (i === index ? { ...a, ...patch } : a))
    );
  }

  function toggleSel(index: number, on: boolean) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (on) next.add(index);
      else next.delete(index);
      return next;
    });
  }

  async function onSave() {
    setBusy(true);
    try {
      const res = await api.saveAccounts(accounts);
      toast.success(`Đã lưu ${res.count} account`);
      await load();
      setSelected(new Set());
    } catch (e) {
      toast.error("Lưu thất bại", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(false);
    }
  }

  async function onStart() {
    const rows = [...selected].map((i) => accounts[i]).filter(Boolean);
    if (!rows.length) {
      toast.message("Chọn ít nhất 1 account");
      return;
    }
    setBusy(true);
    try {
      const res = await api.startAccounts(rows);
      const ok = res.results.filter((r) => r.ok).length;
      toast.success(`Đã mở ${ok}/${res.results.length} cửa sổ`);
    } catch (e) {
      toast.error("Start thất bại", {
        description: e instanceof Error ? e.message : String(e),
      });
    } finally {
      setBusy(false);
    }
  }

  function addRow() {
    setAccounts((prev) => [...prev, { title: "", link: "", group: "" }]);
  }

  function deleteSelected() {
    if (!selected.size) return;
    setAccounts((prev) => prev.filter((_, i) => !selected.has(i)));
    setSelected(new Set());
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <section className="grid gap-3 sm:grid-cols-3">
        <div className="panel-shell relative overflow-hidden p-4 sm:col-span-2">
          <div className="pointer-events-none absolute -right-8 -top-10 size-36 rounded-full bg-primary/20 blur-2xl" />
          <div className="relative flex flex-wrap items-end justify-between gap-3">
            <div>
              <div className="font-mono text-[11px] uppercase tracking-[0.2em] text-primary">
                Fleet
              </div>
              <div className="mt-1 text-3xl font-semibold tracking-tight hud-readout">
                {filtered.length}
                <span className="ml-2 text-base font-normal text-muted-foreground">
                  / {accounts.length} acc
                </span>
              </div>
              <p className="mt-1 text-sm text-muted-foreground">
                Chọn → Start. Save ghi lại Excel.
              </p>
            </div>
            <div className="flex flex-wrap gap-2">
              <Button
                size="lg"
                className="cursor-pointer rounded-xl shadow-[0_0_28px_hsl(var(--glow)/0.35)]"
                onClick={() => void onStart()}
                disabled={busy}
              >
                {busy ? <Loader2 className="animate-spin" /> : <Play />}
                Start ({selected.size})
              </Button>
              <Button
                variant="secondary"
                className="cursor-pointer rounded-xl"
                onClick={() => void onSave()}
                disabled={busy}
              >
                <Save /> Save
              </Button>
            </div>
          </div>
        </div>

        <div className="panel-shell flex flex-col justify-between gap-3 p-4">
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Users className="size-4 text-primary" />
            Quick edit
          </div>
          <div className="flex gap-2">
            <Button variant="outline" className="flex-1 cursor-pointer rounded-xl" onClick={addRow}>
              <Plus /> Acc
            </Button>
            <Button
              variant="outline"
              className="flex-1 cursor-pointer rounded-xl"
              onClick={deleteSelected}
            >
              <Trash2 /> Xoá
            </Button>
          </div>
        </div>
      </section>

      <div className="flex flex-wrap gap-2">
        {groups.map((g) => (
          <button
            key={g}
            type="button"
            onClick={() => setGroup(g)}
            className={cn("chip", group === g && "chip-active")}
          >
            {g}
          </button>
        ))}
      </div>

      <section className="panel-shell flex min-h-0 flex-1 flex-col overflow-hidden">
        <div className="flex items-center justify-between border-b border-border/40 px-4 py-3">
          <div className="font-mono text-[11px] uppercase tracking-[0.18em] text-muted-foreground">
            Account roster
          </div>
          <div className="text-xs text-muted-foreground">link_account.xlsx</div>
        </div>

        {loading ? (
          <div className="flex flex-1 items-center justify-center gap-2 py-16 text-muted-foreground">
            <Loader2 className="animate-spin" /> Đang tải…
          </div>
        ) : (
          <div className="max-h-[58vh] space-y-2 overflow-y-auto p-3">
            {filtered.map((row) => {
              const on = selected.has(row._i);
              return (
                <div
                  key={row._i}
                  className={cn(
                    "row-hit panel-inset grid gap-2 p-3 md:grid-cols-[auto_140px_1fr_110px] md:items-center",
                    on && "row-hit-active"
                  )}
                >
                  <Checkbox
                    checked={on}
                    onCheckedChange={(v) => toggleSel(row._i, !!v)}
                    className="mt-1 md:mt-0"
                  />
                  <Input
                    value={row.title}
                    onChange={(e) => updateRow(row._i, { title: e.target.value })}
                    className="h-9 rounded-lg border-0 bg-background/50 font-medium"
                    placeholder="title"
                  />
                  <Input
                    value={row.link}
                    onChange={(e) => updateRow(row._i, { link: e.target.value })}
                    className="h-9 rounded-lg border-0 bg-background/50 font-mono text-xs"
                    placeholder="game link"
                  />
                  <Input
                    value={row.group}
                    onChange={(e) => updateRow(row._i, { group: e.target.value })}
                    className="h-9 rounded-lg border-0 bg-background/50"
                    placeholder="group"
                  />
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
