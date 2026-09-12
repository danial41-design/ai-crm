import { ProfiledPeopleScreen } from "@/features/alfacrm-people/profiled-people-screen";

/** IFlow/HYBRID use the native funnel. ALFA uses customer/index rows with
 * is_study=0 through its separate typed screen. */
export default function Page() {
  return <ProfiledPeopleScreen alfaKind="leads" iflowView="board" />;
}
