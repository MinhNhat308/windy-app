import { AppShell } from "@/components/app-shell";
import { AutoPanel } from "@/components/auto-panel";

export default function AutoPage() {
  return (
    <AppShell title="Auto" description="Hub mở nhanh các module auto">
      <AutoPanel />
    </AppShell>
  );
}
