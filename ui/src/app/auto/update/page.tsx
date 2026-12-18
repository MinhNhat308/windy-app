import { AppShell } from "@/components/app-shell";
import { UpdatePanel } from "@/components/update-panel";

export default function AutoUpdatePage() {
  return (
    <AppShell title="Cập nhật" description="Tải bản mới và tự cài đặt">
      <UpdatePanel />
    </AppShell>
  );
}
