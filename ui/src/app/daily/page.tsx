import { AppShell } from "@/components/app-shell";
import { DailyQuestPanel } from "@/components/daily-quest-panel";

export default function DailyPage() {
  return (
    <AppShell title="Auto Q Ngày" description="Cấu hình nhiệm vụ hằng ngày">
      <DailyQuestPanel />
    </AppShell>
  );
}
