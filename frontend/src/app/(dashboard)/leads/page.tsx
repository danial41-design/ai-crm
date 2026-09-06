import { ClientsScreen } from "@/features/clients/clients-screen";

/**
 * «Лиды» is not a second database. It is the same lead records as «Клиенты»,
 * opened on the funnel instead of the list — which is why this route renders
 * the same screen rather than a parallel one with its own store.
 */
export default function Page() {
  return <ClientsScreen initialView="board" />;
}
