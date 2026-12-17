import { AppShell } from "@/components/app-shell";
import { TelePanel } from "@/components/tele-panel";

export default function TelePage() {
  return (
    <AppShell title="Tele" description="Teleport NPC — memory sticky">
      <TelePanel />
    </AppShell>
  );
}
