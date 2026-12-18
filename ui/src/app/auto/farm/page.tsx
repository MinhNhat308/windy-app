import { AppShell } from "@/components/app-shell";
import { FarmPanel } from "@/components/farm-panel";

export default function AutoFarmPage() {
  return (
    <AppShell title="Auto Farm" description="Tự đi map · roam gặp quái · giữ lượt">
      <FarmPanel />
    </AppShell>
  );
}
