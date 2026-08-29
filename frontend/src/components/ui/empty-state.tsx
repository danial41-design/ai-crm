import type { LucideIcon } from "lucide-react";
import { Panel } from "./panel";

export function EmptyState({
  icon: Icon,
  title,
  hint,
}: {
  icon: LucideIcon;
  title: string;
  hint: string;
}) {
  return (
    <Panel className="grid place-items-center px-6 py-16 text-center">
      <div className="max-w-md">
        <Icon size={26} className="mx-auto text-muted" />
        <b className="mt-4 block text-[15px] text-heading">{title}</b>
        <p className="mt-2 text-[13px] leading-relaxed text-muted">{hint}</p>
      </div>
    </Panel>
  );
}
