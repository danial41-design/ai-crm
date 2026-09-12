"use client";

import { useEffect, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api } from "@/lib/api";
import type { OrganizationSummary } from "@/lib/contracts";
import { ClientsScreen } from "@/features/clients/clients-screen";
import { AlfaPeopleScreen } from "./alfa-people-screen";

export function ProfiledPeopleScreen({
  alfaKind,
  iflowView,
}: {
  alfaKind: "customers" | "leads";
  iflowView: "list" | "board";
}) {
  const [profile, setProfile] = useState<OrganizationSummary["workspace_profile"] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void api<OrganizationSummary>("/organizations/current")
      .then((organization) => {
        if (active) setProfile(organization.workspace_profile);
      })
      .catch((reason: unknown) => {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось определить режим организации.");
      });
    return () => {
      active = false;
    };
  }, []);

  if (error) {
    return <Panel className="p-5 text-[13px] text-danger">{error}</Panel>;
  }
  if (profile === null) {
    return <Panel className="h-40 animate-pulse bg-panel-subtle"><span className="sr-only">Загрузка…</span></Panel>;
  }
  if (profile === "ALFA") {
    return <AlfaPeopleScreen kind={alfaKind} initialView={iflowView} />;
  }
  return <ClientsScreen initialView={iflowView} />;
}
