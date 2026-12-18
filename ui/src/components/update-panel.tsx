"use client";

import { useEffect, useRef, useState } from "react";
import { Download, Loader2, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";

type CheckResult = {
  ok: boolean;
  local?: string;
  remote?: string;
  newer?: boolean;
  notes?: string;
  package_url?: string;
  entry_folder?: string;
  entry_exe?: string;
  error?: string;
};

type Progress = { phase: string; message: string; percent: number; error: string };

export function UpdatePanel() {
  const [checking, setChecking] = useState(false);
  const [updating, setUpdating] = useState(false);
  const [res, setRes] = useState<CheckResult | null>(null);
  const [prog, setProg] = useState<Progress | null>(null);
  const pollRef = useRef<number | null>(null);

  async function doCheck() {
    setChecking(true);
    try {
      const r = (await fetch("/api/update/check").then((x) => x.json())) as CheckResult;
      setRes(r);
      if (!r.ok) toast.error(r.error || "Không kiểm tra được");
      else if (!r.newer) toast.info(`Đã mới nhất (${r.local})`);
      else toast.success(`Có bản mới ${r.remote}`);
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    } finally {
      setChecking(false);
    }
  }

  function stopPoll() {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }

  async function doUpdate() {
    if (!res?.package_url) return;
    setUpdating(true);
    try {
      await fetch("/api/update/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          package_url: res.package_url,
          version: res.remote,
          entry_folder: res.entry_folder,
          entry_exe: res.entry_exe,
        }),
      });
      // Poll progress; when it reaches applying/done, close so the .bat
      // can replace files and relaunch the new build.
      stopPoll();
      pollRef.current = window.setInterval(async () => {
        try {
          const p = (await fetch("/api/update/progress").then((x) => x.json())) as Progress;
          setProg(p);
          if (p.phase === "error") {
            stopPoll();
            setUpdating(false);
            toast.error(p.error || "Cập nhật lỗi");
          } else if (p.phase === "done") {
            stopPoll();
            toast.success(p.message || "Đã cập nhật — đang mở lại bản mới");
            // tell the app to exit so the swap .bat can run
            setTimeout(() => { void fetch("/api/update/quit", { method: "POST" }); }, 800);
          }
        } catch {
          /* api may go down as the app exits — that's expected */
        }
      }, 500);
    } catch (e) {
      setUpdating(false);
      toast.error(e instanceof Error ? e.message : String(e));
    }
  }

  useEffect(() => () => stopPoll(), []);

  const pct = prog?.percent ?? 0;
  const busy = updating && prog && prog.phase !== "done" && prog.phase !== "error";

  return (
    <div className="panel-shell p-6">
      <div className="flex items-center gap-4">
        <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/15 text-primary ring-1 ring-primary/25">
          <RefreshCw className="size-6" />
        </div>
        <div>
          <div className="text-xl font-semibold tracking-tight">Cập nhật App</div>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {res?.local
              ? `Bản hiện tại: ${res.local}${res.remote ? ` · mới nhất: ${res.remote}` : ""}`
              : "Bấm Kiểm tra để xem có bản mới"}
          </p>
        </div>
      </div>

      <div className="mt-5 flex flex-wrap gap-2">
        <Button onClick={() => void doCheck()} disabled={checking || updating} variant="secondary">
          {checking ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
          Kiểm tra
        </Button>
        {res?.newer && res.package_url && !updating && (
          <Button onClick={() => void doUpdate()} className="bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30">
            <Download className="size-4" />
            Cập nhật lên {res.remote}
          </Button>
        )}
      </div>

      {updating && prog && (
        <div className="mt-5">
          <div className="mb-1 flex items-center justify-between text-sm">
            <span className="text-muted-foreground">{prog.message || "Đang cập nhật…"}</span>
            <span className="font-mono">{pct}%</span>
          </div>
          <div className="h-2.5 w-full overflow-hidden rounded-full bg-secondary">
            <div
              className="h-full rounded-full bg-emerald-400 transition-[width] duration-300"
              style={{ width: `${Math.max(2, pct)}%` }}
            />
          </div>
          {busy && <p className="mt-2 text-xs text-muted-foreground">Đừng đóng app — sẽ tự khởi động lại khi xong.</p>}
        </div>
      )}

      {res?.newer && res.notes && !updating && (
        <div className="mt-4 whitespace-pre-wrap rounded-lg bg-secondary/40 p-3 text-sm text-muted-foreground">
          {res.notes}
        </div>
      )}
      {res && !res.ok && <p className="mt-3 text-sm text-red-400">{res.error}</p>}
    </div>
  );
}
