import { BarChart3, MessageSquare, SlidersHorizontal, Users, type LucideIcon } from "lucide-react";

export type WorkspaceRoute = {
  href: string;
  label: string;
  description: string;
  icon: LucideIcon;
};

/**
 * Single source of truth for the workspace: the sidebar renders it, the header
 * derives its title and subtitle from it, and the four entries are exactly the
 * tabs the architecture fixes for the dashboard.
 */
export const WORKSPACE_NAV: readonly WorkspaceRoute[] = [
  {
    href: "/clients",
    label: "Клиенты",
    description: "Воронка продаж и работа AI по клиентам.",
    icon: Users,
  },
  {
    href: "/messages",
    label: "Сообщения",
    description: "Единый центр диалогов по всем каналам.",
    icon: MessageSquare,
  },
  {
    href: "/analytics",
    label: "Аналитика",
    description: "Метрики воронки за выбранный период.",
    icon: BarChart3,
  },
  {
    href: "/settings",
    label: "Настройки",
    description: "Компания, доступы, интеграции и автоматизации.",
    icon: SlidersHorizontal,
  },
];

export function routeFor(pathname: string): WorkspaceRoute | undefined {
  return WORKSPACE_NAV.find((route) => pathname.startsWith(route.href));
}
