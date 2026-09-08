import {
  BarChart3,
  Bell,
  BookOpen,
  Building2,
  GraduationCap,
  ListTodo,
  MessageSquare,
  ShieldCheck,
  Sparkles,
  Star,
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
export const WORKSPACE_NAV: readonly WorkspaceRoute[] = [
  { key: "ai", label: "ИИ", icon: Sparkles, action: "ai" },
  {
    key: "analytics",
    label: "Аналитика",
    icon: BarChart3,
    href: "/analytics",
    description: "Метрики воронки за выбранный период.",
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
    description: "Воронка продаж и работа AI по клиентам.",
  },
  {
    key: "messages",
    label: "Сообщения",
    icon: MessageSquare,
    href: "/messages",
    description: "Единый центр диалогов по всем каналам.",
    badge: "messages",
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
    description: "Те же карточки клиентов на канбан-воронке.",
  },
  { key: "companies", label: "Юр. лица", icon: Building2, href: "/companies", description: "Организации, филиалы и реквизиты." },
  { key: "informer", label: "Информер", icon: Bell, href: "/informer", description: "Коммуникации и история изменений." },
  { key: "directories", label: "Справочники", icon: SlidersHorizontal, href: "/directories", description: "Предметы, аудитории, статусы и источники." },
  {
    key: "settings",
    label: "Доступ в CRM",
    icon: ShieldCheck,
    href: "/settings",
    description: "Компания, доступы, интеграции и автоматизации.",
  },
  { key: "club", label: "Бизнес клуб «Лидеры образования»", icon: Star, soon: "скоро" },
];

/** Longest match wins, so `/leads` never resolves to the `/` prefix of another. */
export function routeFor(pathname: string): WorkspaceRoute | undefined {
  return [...WORKSPACE_NAV]
    .filter((route) => route.href && pathname.startsWith(route.href))
    .sort((a, b) => b.href!.length - a.href!.length)[0];
}

export const HOME_HREF = "/clients";
