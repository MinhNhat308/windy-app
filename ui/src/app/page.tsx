import { AppShell } from "@/components/app-shell";
import { AccountsPanel } from "@/components/accounts-panel";

export default function HomePage() {
  return (
    <AppShell title="Main" description="Quản lý account & mở game">
      <AccountsPanel />
    </AppShell>
  );
}
