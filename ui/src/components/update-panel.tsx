"use client";

import { useState } from "react";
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

export function UpdatePanel() {
  const [checking, setChecking] = useState(false);
  const [applying, setApplying] = useState(false);
  const [res, setRes] = useState<CheckResult | null>(null);

  async function doCheck() {
    setChecking(true);
    try {
      const r = await fetch("/api/update/check").then((x) => x.json()) as CheckResult;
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

  async function doUpdate() {
    if (!res?.package_url) return;
    setApplying(true);
    try {
      const r = await fetch("/api/update/apply", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          package_url: res.package_url,
          version: res.remote,
          entry_folder: res.entry_folder,
          entry_exe: res.entry_exe,
        }),
      }).then((x) => x.json());
      if (r.ok) {
        toast.success(r.detail || "Đang cập nhật…");
        if (r.restart) {
          toast.info("App sẽ tự đóng và mở lại bản mới");
        }
      } else {
        toast.error(r.error || "Cập nhật lỗi");
      }
    } catch (e) {
      toast.error(e instanceof Error ? e.message : String(e));
    } finally {
      setApplying(false);
    }
  }

  return (
    <div className="panel-shell p-6">
      <div className="flex items-center gap-4">
        <div className="flex size-12 items-center justify-center rounded-2xl bg-primary/15 text-primary ring-1 ring-primary/25">
          <RefreshCw className="size-6" />
        </div>
        <div>
          <div className="text-xl font-semibold tracking-tight">Cập nhật App</div>
          <p className="mt-0.5 text-sm text-muted-foreground">
            {res?.local ? `Bản hiện tại: ${res.local}${res.remote ? ` · mới nhất: ${res.remote}` : ""}` : "Bấm Kiểm tra để xem có bản mới"}
          </p>
        </div>
      </div>

      <div className="mt-5 flex flex-wrap gap-2">
        <Button onClick={() => void doCheck()} disabled={checking || applying} variant="secondary">
          {checking ? <Loader2 className="size-4 animate-spin" /> : <RefreshCw className="size-4" />}
          Kiểm tra
        </Button>
        {res?.newer && res.package_url && (
          <Button onClick={() => void doUpdate()} disabled={applying} className="bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30">
            {applying ? <Loader2 className="size-4 animate-spin" /> : <Download className="size-4" />}
            Cập nhật lên {res.remote}
          </Button>
        )}
      </div>

      {res?.newer && res.notes && (
        <div className="mt-4 whitespace-pre-wrap rounded-lg bg-secondary/40 p-3 text-sm text-muted-foreground">
          {res.notes}
        </div>
      )}
      {res && !res.ok && (
        <p className="mt-3 text-sm text-red-400">{res.error}</p>
      )}
    </div>
  );
}
