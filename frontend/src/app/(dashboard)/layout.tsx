import { Sidebar } from "@/components/layout/sidebar";
import { WorkspaceHeader } from "@/components/layout/workspace-header";

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <div
      className="workspace flex h-[calc(100dvh-60px)] bg-surface font-sans text-fg
                 md:grid md:h-screen md:grid-cols-[78px_minmax(0,1fr)]
                 lg:grid-cols-[252px_minmax(0,1fr)]"
    >
      <Sidebar />
      <div className="flex min-h-0 min-w-0 flex-col overflow-hidden">
        <WorkspaceHeader />
        <main className="min-h-0 min-w-0 flex-1 overflow-y-auto p-4 md:p-6">{children}</main>
      </div>
    </div>
  );
}
