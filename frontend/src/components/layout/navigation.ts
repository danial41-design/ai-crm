import {
  BarChart3,
  Bell,
  BookOpen,
  Building2,
  GraduationCap,
  ListTodo,
  MessageSquare,
  PhoneCall,
  ShieldCheck,
  Sparkles,
  KeyRound,
  Target,
  Ticket,
  Users,
  UsersRound,
  Wallet,
  SlidersHorizontal,
  type LucideIcon,
} from "lucide-react";

export type WorkspaceRoute = {
  key: string;
  label: string;
  icon: LucideIcon;
  /** Present only for sections that actually exist. */
  href?: string;
  /** Subtitle under the page title in the header. */
  description?: string;
  /** Opens the AI assistant panel rather than navigating anywhere. */
  action?: "ai";
  /** Live counter in the rail. */
  badge?: "messages";
  /** Set on a section the product has not built yet; the entry renders inert
   *  with this as its label rather than linking somewhere that 404s. */
  soon?: string;
};

/**
 * Narrow a rail to what this member may open.
 *
 * `menu` is the list `/auth/me` returns — the backend's own answer, computed
 * from the member's roles. Filtering here is presentation only: the same keys
 * gate the routes, and every API behind them checks its own permission, so
 * hiding an entry is a convenience rather than the control.
 *
 * A `null` menu means "not loaded yet"; the full rail is shown rather than an
 * empty one, so the workspace does not flicker down to nothing on every reload.
 */
export function visibleNav(
  routes: readonly WorkspaceRoute[],
  menu: readonly string[] | null,
): readonly WorkspaceRoute[] {
  if (menu === null) return routes;
  const allowed = new Set(menu);
  return routes.filter((route) => route.action === "ai" || route.soon || allowed.has(route.key));
}

export type WorkspaceProfile = "IFLOW" | "ALFA" | "HYBRID";

const CALLS_ROUTE: WorkspaceRoute = {
  key: "calls",
  label: "Звонки",
  icon: PhoneCall,
  href: "/calls",
  description: "Очередь звонков, история разговоров и работа голосового AI.",
};

/**
 * The workspace rail.
 *
 * Structure and order come from the CRM this replaces, so an operator moving
 * across finds the same list in the same sequence. What is deliberately *not*
 * carried over is the pretence that all of it is built: this product ships
 * clients, conversations, analytics and settings, and the education-vertical
 * sections around them are marked, unclickable, and impossible to mistake for
 * working screens.
 *
 * `Лиды` is not a second database. It is the same lead records as `Клиенты`,
 * opened on the funnel view instead of the list — one entity, two shapes.
 */
const IFLOW_NAV: readonly WorkspaceRoute[] = [
  {
    key: "leads",
    label: "Лиды",
    icon: Target,
    href: "/leads",
    description: "Воронка привлечения, касания ИИ и работа менеджера.",
  },
  {
    key: "messages",
    label: "Сообщения",
    icon: MessageSquare,
    href: "/messages",
    description: "Единый центр диалогов по всем каналам.",
    badge: "messages",
  },
  CALLS_ROUTE,
  {
    key: "analytics",
    label: "Аналитика",
    icon: BarChart3,
    href: "/analytics",
    description: "Лиды, сообщения и результат работы касатора.",
  },
  {
    key: "settings",
    label: "Настройки",
    icon: ShieldCheck,
    href: "/settings",
    description: "Компания, доступы, интеграции и автоматизации.",
  },
];

const ALFA_NAV: readonly WorkspaceRoute[] = [
  { key: "ai", label: "ИИ", icon: Sparkles, action: "ai" },
  {
    key: "analytics",
    label: "Аналитика",
    icon: BarChart3,
    href: "/analytics",
    description: "Операционные отчёты по клиентам, урокам и финансам.",
  },
  {
    key: "lessons",
    label: "Уроки",
    icon: BookOpen,
    href: "/lessons",
    description: "Расписание, преподаватели, группы и ученики на занятиях.",
  },
  { key: "tasks", label: "Задачи", icon: ListTodo, href: "/tasks", description: "Задачи сотрудников и контроль исполнения." },
  {
    key: "clients",
    label: "Клиенты",
    icon: Users,
    href: "/clients",
    description: "Действующие клиенты, обучение, оплаты и история работы.",
  },
  { key: "groups", label: "Группы", icon: UsersRound, href: "/groups", description: "Учебные группы, состав и расписание." },
  { key: "teachers", label: "Педагоги", icon: GraduationCap, href: "/teachers", description: "Управление преподавателями и их расписанием." },
  { key: "finance", label: "Финансы", icon: Wallet, href: "/finance", description: "Платежи, скидки и бонусы клиентов." },
  { key: "passes", label: "Абонементы", icon: Ticket, href: "/passes", description: "Тарифы и абонементы учеников." },
  {
    key: "leads",
    label: "Лиды",
    icon: Target,
    href: "/leads",
    description: "Ручная воронка, карточки лидов и перевод в клиента.",
  },
  { key: "companies", label: "Юр. лица", icon: Building2, href: "/companies", description: "Организации, филиалы и реквизиты." },
  { key: "informer", label: "Информер", icon: Bell, href: "/informer", description: "Коммуникации и история изменений." },
  { key: "directories", label: "Справочники", icon: SlidersHorizontal, href: "/directories", description: "Предметы, аудитории, статусы и источники." },
  {
    key: "settings",
    label: "Настройки",
    icon: ShieldCheck,
    href: "/settings",
    description: "Компания, доступы, интеграции и автоматизации.",
  },
  {
    key: "access",
    label: "Доступ в CRM",
    icon: KeyRound,
    href: "/access",
    description: "Управление сотрудниками, ролями и правами доступа.",
  },
];

const HYBRID_NAV: readonly WorkspaceRoute[] = [
  ...ALFA_NAV.slice(0, 5),
  {
    key: "messages",
    label: "Сообщения",
    icon: MessageSquare,
    href: "/messages",
    description: "Переписки AlfaCRM, менеджеров и AI в одном месте.",
    badge: "messages",
  },
  CALLS_ROUTE,
  ...ALFA_NAV.slice(5),
];

/** Navigation is a product profile, not a role trick. The backend persists the
 * profile per organization and all views continue to enforce permissions. */
export function workspaceNav(profile: WorkspaceProfile): readonly WorkspaceRoute[] {
  if (profile === "IFLOW") return IFLOW_NAV;
  // Settings are an IFlowCRM control surface (AI, funnels, integrations and
  // automation). An AlfaCRM-only organization works from the operational
  // sections and must not see this item at all. Keep ALFA_NAV itself intact so
  // HYBRID can still include Settings in the same place.
  if (profile === "ALFA") return ALFA_NAV.filter((route) => route.key !== "settings");
  return HYBRID_NAV;
}

/** Kept for consumers that render without an organization profile. */
export const WORKSPACE_NAV = HYBRID_NAV;

/** Longest match wins, so `/leads` never resolves to the `/` prefix of another. */
export function routeFor(
  pathname: string,
  profile: WorkspaceProfile = "HYBRID",
): WorkspaceRoute | undefined {
  return [...workspaceNav(profile)]
    .filter((route) => route.href && pathname.startsWith(route.href))
    .sort((a, b) => b.href!.length - a.href!.length)[0];
}

export const HOME_HREF = "/clients";
