import { AccessGuard } from "@/components/layout/access-guard";
import { WorkspaceShell } from "@/components/layout/workspace-shell";

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <WorkspaceShell>
      {/* Inside the shell, so a refused section still renders the rail and the
          header the member can navigate away with. */}
      <AccessGuard>{children}</AccessGuard>
    </WorkspaceShell>
  );
}
