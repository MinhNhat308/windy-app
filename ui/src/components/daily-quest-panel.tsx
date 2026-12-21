"use client";

import { useEffect, useState } from "react";
import { CalendarCheck, Gift, PawPrint, Repeat2, Save } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";

const groups = [
  { title: "Quà và nhiệm vụ", icon: Gift, quests: [
    ["daily_rewards", "Nhận / Rút quà hằng ngày"],
    ["htpb", "Auto Tự động hoàn thành phụ bản"],
    ["tu_hanh", "Auto Hoàn thành Nhiệm vụ Tu hành"],
    ["tiem_thuoc", "Auto Nhiệm vụ Tiệm Thuốc"],
    ["tru_ma", "Auto Trừ Ma"], ["tri_an", "Auto Trị An"],
    ["than_tu", "Auto Thần Tu"], ["guild_quest", "Auto Q Bang"],
    ["rounds_200", "Nhiệm vụ 200 vòng"], ["handbook", "Auto Sổ Tay"],
  ] },
  { title: "Pet và leo tháp", icon: PawPrint, quests: [
    ["nuoi_tinh_linh", "Auto Nuôi Tinh Linh"],
    ["pet_rounds", "Auto Pet Vòng"], ["pet_battle", "Auto Đấu Pet"],
    ["tower", "Auto Leo Tháp"], ["pet_tower", "Auto Leo Tháp Pet"],
  ] },
  { title: "Đổi vật phẩm", icon: Repeat2, quests: [
    ["thoi_trang", "Rút thưởng thời trang (Tủ Đồ)"],
    ["exchange_activity", "Auto Đổi Năng Nổ"], ["exchange_voucher", "Auto Đổi Kim Phiếu"],
  ] },
];
const questNames = new Map(groups.flatMap(({ quests }) => quests.map(([id, name]) => [id, name] as const)));
const ids = [
  "daily_rewards", "htpb", "tu_hanh", "tiem_thuoc", "tru_ma", "tri_an", "than_tu", "guild_quest",
  "nuoi_tinh_linh", "pet_rounds", "pet_battle", "rounds_200", "tower", "pet_tower",
  "handbook", "thoi_trang", "exchange_activity", "exchange_voucher",
];
const materialIds = groups[2].quests.map(([id]) => id).filter((id) => id !== "thoi_trang");
// Quests with a real backend handler wired in api_server.daily_run.
const IMPLEMENTED = new Set(["tri_an", "daily_rewards", "nuoi_tinh_linh", "htpb", "thoi_trang", "tu_hanh", "tiem_thuoc"]);
const ADMIN_NOTE: Record<string, string> = {
  tri_an: "Đến bước chọn [Vòng]",
  daily_rewards: "Mở Z · nhận 5 mốc",
  nuoi_tinh_linh: "Icon HUD · nuôi 2 lần",
  htpb: "Icon HUD · bỏ qua nếu thiếu VIP Lam",
  thoi_trang: "Phím C · Tủ đồ · chỉ lượt free",
  tu_hanh: "NPC Vô Ưu Tộc · tiêu 200.000 bạc",
  tiem_thuoc: "OCR đích · hái 5 Hóa Kinh Cúc · trả Bác Sĩ Vương (2 vòng/ngày)",
};
const storageKey = "windy.daily-quests.v1";

export function DailyQuestPanel() {
  const [selected, setSelected] = useState<string[]>([]);
  const [materials, setMaterials] = useState<Record<string, string>>({});
  const [status, setStatus] = useState("");
  const [ready, setReady] = useState(false);
  const [title, setTitle] = useState("");
  const [running, setRunning] = useState(false);
  const queue = ids.filter((id) => selected.includes(id));

  useEffect(() => {
    try {
      const raw = localStorage.getItem(storageKey);
      if (raw) {
        const saved = JSON.parse(raw);
        if (typeof saved?.title === "string") setTitle(saved.title);
        if (Array.isArray(saved?.selected)) {
          setSelected(ids.filter((id) => saved.selected.includes(id)));
        }
        setMaterials(Object.fromEntries(materialIds.map((id) => [
          id, typeof saved?.materials?.[id] === "string" ? saved.materials[id] : "",
        ])));
      }
    } catch {
      setStatus("Không đọc được cấu hình đã lưu.");
    } finally {
      setReady(true);
    }
  }, []);

  function save() {
    try {
      localStorage.setItem(storageKey, JSON.stringify({ selected: queue, materials, title: title.trim() }));
      setStatus("Đã lưu cấu hình Auto Q Ngày.");
    } catch {
      setStatus("Không lưu được cấu hình Auto Q Ngày.");
    }
  }

  function selectAll(value: boolean) {
    setSelected(value ? ids : []);
    setStatus("Có thay đổi chưa lưu.");
  }

  async function run(dryRun = false) {
    setRunning(true);
    setStatus(dryRun ? "Đang kiểm tra trạng thái Tu hành / Tiệm Thuốc (không tốn gì)…" : "Đang chạy Q Ngày…");
    try {
      const { results } = await api.runDaily(title.trim(), dryRun ? ["tu_hanh", "tiem_thuoc"] : queue, dryRun);
      const last = results.find((item) => item.status !== "skipped");
      const skipped = results.filter((item) => item.status === "skipped").length;
      setStatus([last?.detail, skipped ? `Bỏ qua ${skipped} mục chưa triển khai.` : ""].filter(Boolean).join(" "));
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "Không chạy được Q Ngày.");
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-4">
      <section className="panel-shell flex flex-wrap items-center justify-between gap-4 p-5">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <CalendarCheck className="size-6 text-primary" /> Auto Q Ngày
          </h1>
          <p className="mt-1 text-sm text-muted-foreground">Trị An: dịch chuyển tới Trưởng Cận Vệ Đông Huyền, mở hội thoại và chọn nhiệm vụ [Vòng] bằng click nền. Tiệm Thuốc: OCR dòng đích để biết Kỵ Bình Nguyên / Lê Dương Đảo, hái 5 Hóa Kinh Cúc rồi trả tại Bác Sĩ Vương.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="secondary">Đã chọn {selected.length}/{ids.length}</Badge>
          <Button variant="outline" disabled={!ready || running} onClick={() => selectAll(true)}>Chọn tất cả</Button>
          <Button variant="outline" disabled={!ready || running} onClick={() => selectAll(false)}>Bỏ chọn</Button>
          <Button variant="outline" disabled={!ready || running} onClick={save}><Save aria-hidden /> Lưu cấu hình</Button>
        </div>
        <div className="flex w-full flex-wrap items-center gap-2">
          <Label htmlFor="daily-window">Cửa sổ game</Label>
          <Input id="daily-window" className="w-52" placeholder="Tên cửa sổ, ví dụ: cloudy" disabled={!ready || running} value={title} onChange={(event) => {
            setTitle(event.target.value);
            setStatus("Có thay đổi chưa lưu.");
          }} />
          <Button disabled={!ready || running || !title.trim() || !queue.some((id) => IMPLEMENTED.has(id))} onClick={() => void run()}>
            {running ? "Đang chạy…" : "Chạy Q Ngày"}
          </Button>
          <Button variant="outline" disabled={!ready || running || !title.trim()} onClick={() => void run(true)}>
            Kiểm tra Tu hành / Tiệm Thuốc
          </Button>
        </div>
        <p role="status" className="w-full text-sm text-muted-foreground" hidden={!status}>{status}</p>
      </section>

      <section className="panel-shell space-y-2 p-4" aria-labelledby="daily-queue-title">
        <h2 id="daily-queue-title" className="font-semibold">Thứ tự chạy dự kiến</h2>
        {queue.length === 0 ? (
          <p className="text-sm text-muted-foreground">Chọn nhiệm vụ bên dưới để xem thứ tự chạy.</p>
        ) : (
          <ol className="flex list-none flex-wrap gap-2">
            {queue.map((id, index) => (
              <li key={id}><Badge variant="secondary">{index + 1}. {questNames.get(id)}</Badge></li>
            ))}
          </ol>
        )}
      </section>

      <div className="grid items-start gap-4 lg:grid-cols-3">
        {groups.map(({ title, icon: Icon, quests }) => (
          <section className="panel-shell p-4" key={title}>
            <h2 className="mb-3 flex items-center gap-2 font-semibold"><Icon className="size-5 text-primary" /> {title}</h2>
            <ul className="divide-y divide-border/60">
              {quests.map(([id, name]) => (
                <li className="space-y-2 py-3" key={id}>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Checkbox id={id} disabled={!ready || running} checked={selected.includes(id)} onCheckedChange={(checked) => {
                        setSelected((current) => checked === true ? [...current, id] : current.filter((item) => item !== id));
                        setStatus("Có thay đổi chưa lưu.");
                      }} />
                      <Label className="cursor-pointer leading-snug" htmlFor={id}>{name}</Label>
                    </div>
                    <Badge variant={IMPLEMENTED.has(id) ? "default" : "outline"}>
                      {ADMIN_NOTE[id] ?? (IMPLEMENTED.has(id) ? "Sẵn sàng" : "Chưa triển khai")}
                    </Badge>
                  </div>
                  {materialIds.includes(id) && (
                    <Input aria-label={`Nguyên liệu: ${name}`} placeholder="Nhập tên nguyên liệu để đổi" disabled={!ready || running} value={materials[id] ?? ""} onChange={(event) => {
                      setMaterials({ ...materials, [id]: event.target.value });
                      setStatus("Có thay đổi chưa lưu.");
                    }} />
                  )}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </div>
  );
}
