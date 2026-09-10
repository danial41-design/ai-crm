"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { AccessRole, AccessUser, AccessUserPage, PermissionCatalog } from "@/lib/contracts";

/* ==========================================================================
   Everything «Доступ в CRM» reads.

   Users are paged on the server — an organization's staff list is small today
   but the endpoint is the one that would carry a large one. Roles and the
   permission catalogue are small, fixed sets fetched whole.
   ========================================================================== */

export type UserQuery = {
  search: string;
  status: string;
  roleKey: string;
  branchId: string;
  page: number;
  pageSize: number;
};

export function buildUserQuery(query: UserQuery): string {
  const params = new URLSearchParams();
  params.set("page", String(query.page));
  params.set("page_size", String(query.pageSize));
  if (query.search.trim()) params.set("search", query.search.trim());
  if (query.status) params.set("status", query.status);
  if (query.roleKey) params.set("role", query.roleKey);
  if (query.branchId) params.set("branch_id", query.branchId);
  return params.toString();
}

type UsersResult = { key: string; items: AccessUser[]; total: number; error: string };

async function fetchUsers(search: string): Promise<UsersResult> {
  try {
    const page = await api<AccessUserPage>(`/access/users?${search}`);
    return { key: search, items: page.items, total: page.total, error: "" };
  } catch (reason) {
    return {
      key: search,
      items: [],
      total: 0,
      error: reason instanceof Error ? reason.message : "Не удалось загрузить сотрудников.",
    };
  }
}

export function useAccessUsers(query: UserQuery) {
  // The result carries the query it answers, so `loading` is derived rather
  // than a second flag raised as the effect fires.
  const [result, setResult] = useState<UsersResult>({ key: "", items: [], total: 0, error: "" });
  const search = buildUserQuery(query);

  useEffect(() => {
    let active = true;
    void (async () => {
      const next = await fetchUsers(search);
      if (active) setResult(next);
    })();
    return () => {
      active = false;
    };
  }, [search]);

  const reload = useCallback(async () => {
    setResult(await fetchUsers(search));
  }, [search]);

  /**
   * Show a change to one row before the server has confirmed it.
   *
   * The caller keeps the previous row and applies it again if the request fails,
   * so this is a preview rather than a claim. Deliberately narrow: it edits a row
   * already on screen and cannot add, remove or reorder one, because a row that
   * appeared optimistically and then vanished is worse than a moment's wait.
   */
  const patchLocally = useCallback((membershipId: string, changes: Partial<AccessUser>) => {
    setResult((current) => ({
      ...current,
      items: current.items.map((user) =>
        user.membership_id === membershipId ? { ...user, ...changes } : user,
      ),
    }));
  }, []);

  return {
    users: result.items,
    total: result.total,
    loading: result.key !== search,
    error: result.error,
    reload,
    patchLocally,
  };
}

type RolesResult = { roles: AccessRole[]; error: string };

async function fetchRoles(): Promise<RolesResult> {
  try {
    return { roles: await api<AccessRole[]>("/access/roles"), error: "" };
  } catch (reason) {
    return {
      roles: [],
      error: reason instanceof Error ? reason.message : "Не удалось загрузить роли.",
    };
  }
}

export function useRoles(enabled: boolean) {
  const [result, setResult] = useState<RolesResult | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void (async () => {
      const next = await fetchRoles();
      if (active) setResult(next);
    })();
    return () => {
      active = false;
    };
  }, [enabled]);

  const reload = useCallback(async () => {
    if (!enabled) return;
    setResult(await fetchRoles());
  }, [enabled]);

  return {
    roles: result?.roles ?? [],
    loading: result === null && enabled,
    error: result?.error ?? "",
    reload,
  };
}

/** The permission tree's source. Fetched once — it describes the product, not
 *  the organization, so nothing invalidates it during a session. */
export function useCatalog(enabled: boolean) {
  const [catalog, setCatalog] = useState<PermissionCatalog | null>(null);

  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void (async () => {
      try {
        const next = await api<PermissionCatalog>("/access/permissions");
        if (active) setCatalog(next);
      } catch {
        // The role editor refuses to open without it; the list still works.
      }
    })();
    return () => {
      active = false;
    };
  }, [enabled]);

  return catalog;
}
