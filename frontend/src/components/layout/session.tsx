"use client";

import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { api } from "@/lib/api";
import type { Me, Member, OrganizationSummary } from "@/lib/contracts";

type SessionValue = {
  me: Me | null;
  org: OrganizationSummary | null;
  members: Member[];
  /** False when the role lacks `users.read`. Owner pickers hide rather than
   *  render an empty list that looks broken. */
  canReadMembers: boolean;
  byMembership: Map<string, Member>;
  displayName: string;
  /** Sections this member may open, or `null` until `/auth/me` answers. */
  menu: string[] | null;
  /**
   * Whether the member holds a permission.
   *
   * For hiding controls the member cannot use — never as the control itself.
   * Every endpoint behind these buttons checks the same permission server-side,
   * which is what actually stops the action.
   */
  can: (permission: string) => boolean;
};

const EMPTY: SessionValue = {
  me: null,
  org: null,
  members: [],
  canReadMembers: false,
  byMembership: new Map(),
  displayName: "",
  menu: null,
  // Before `/auth/me` answers nothing is known, so nothing is claimed.
  can: () => false,
};

const SessionContext = createContext<SessionValue>(EMPTY);

/**
 * Who is signed in, which organization, and who else can own a record.
 *
 * Fetched once per mounted workspace and shared, because the header, the owner
 * column and the owner filter all need the same three answers. Each request is
 * settled independently: a role without `users.read` still gets a working
 * header instead of an empty workspace.
 */
export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [org, setOrg] = useState<OrganizationSummary | null>(null);
  const [members, setMembers] = useState<Member[] | null>(null);

  useEffect(() => {
    let active = true;
    void (async () => {
      const [meResult, orgResult, membersResult] = await Promise.allSettled([
        api<Me>("/auth/me"),
        api<OrganizationSummary>("/organizations/current"),
        api<Member[]>("/organizations/current/members"),
      ]);
      if (!active) return;
      if (meResult.status === "fulfilled") setMe(meResult.value);
      if (orgResult.status === "fulfilled") setOrg(orgResult.value);
      setMembers(membersResult.status === "fulfilled" ? membersResult.value : []);
    })();
    return () => {
      active = false;
    };
  }, []);

  const value = useMemo<SessionValue>(() => {
    const list = members ?? [];
    const byMembership = new Map(list.map((member) => [member.membership_id, member]));
    const self = me ? byMembership.get(me.membership_id) : undefined;
    const granted = new Set(me?.permissions ?? []);
    return {
      me,
      org,
      members: list,
      canReadMembers: list.length > 0,
      byMembership,
      displayName: self?.full_name || self?.email || "",
      menu: me ? (me.menu ?? []) : null,
      // The owner role holds `*`, which stands for every permission there is.
      can: (permission: string) => granted.has("*") || granted.has(permission),
    };
  }, [me, org, members]);

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  return useContext(SessionContext);
}

/** "Анна Петрова" → "Анна П." — enough to identify an owner in a table cell. */
export function shortName(member: Member | undefined): string {
  if (!member) return "";
  const full = (member.full_name || "").trim();
  if (!full) return member.email;
  const [first, second] = full.split(/\s+/);
  return second ? `${first} ${second[0].toLocaleUpperCase("ru-RU")}.` : first;
}
