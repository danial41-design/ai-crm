"use client";

import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/layout/session";
import { api } from "@/lib/api";
import type { Branch, Teacher, TeacherPage } from "@/lib/contracts";
import type { QuickFilter, Sort, TeacherFilters } from "./model";

/** Everything that decides which page of teachers to ask for. */
export type TeacherQuery = {
  search: string;
  quick: QuickFilter;
  filters: TeacherFilters;
  sort: Sort;
  page: number;
  pageSize: number;
  /** Whose records «Я — ответственный» means. */
  myMembershipId: string | null;
};

/** Turns the screen's state into the query string `GET /teachers` understands.
 *
 *  Exported so a test can assert the mapping without a browser: every control on
 *  screen has to end up as a parameter the server acts on, which is the whole
 *  point of paging and filtering server-side.
 */
export function buildQuery(query: TeacherQuery): string {
  const params = new URLSearchParams();
  params.set("page", String(query.page));
  params.set("page_size", String(query.pageSize));
  if (query.sort) {
    params.set("sort", query.sort.key);
    params.set("order", query.sort.dir);
  }
  if (query.search.trim()) params.set("search", query.search.trim());

  // The chip is a coarse scope; the panel refines it. A status chosen in the
  // panel wins over the chip's own, so the two cannot contradict each other.
  if (query.quick === "archived") params.set("archived", "true");
  else if (query.quick !== "all") params.set("archived", "false");
  if (query.quick === "mine" && query.myMembershipId) {
    params.set("manager_id", query.myMembershipId);
  }

  const { filters } = query;
  if (filters.name.trim()) params.set("search", filters.name.trim());
  if (filters.status) params.set("status", filters.status);
  if (filters.gender) params.set("gender", filters.gender);
  if (filters.branchId) params.set("branch_id", filters.branchId);
  if (filters.managerId) params.set("manager_id", filters.managerId);
  if (filters.bornFrom) params.set("born_from", filters.bornFrom);
  if (filters.bornTo) params.set("born_to", filters.bornTo);
  if (filters.hasPhone) params.set("has_phone", "true");
  return params.toString();
}

export type TeachersData = {
  teachers: Teacher[];
  total: number;
  loading: boolean;
  error: string;
  reload: () => Promise<void>;
};

type Result = { key: string; items: Teacher[]; total: number; error: string };

/** Fetches one page and folds a failure into the same shape as a success, so the
 *  caller never has to hold "loaded" and "failed" as two separate states. */
async function fetchPage(search: string): Promise<Result> {
  try {
    const page = await api<TeacherPage>(`/teachers?${search}`);
    return { key: search, items: page.items, total: page.total, error: "" };
  } catch (reason) {
    return {
      key: search,
      items: [],
      total: 0,
      error: reason instanceof Error ? reason.message : "Не удалось загрузить педагогов.",
    };
  }
}

/** One page of teachers, refetched whenever the query changes. */
export function useTeachers(query: TeacherQuery): TeachersData {
  // The result carries the query it answers, so `loading` is derived from whether
  // we already hold an answer for the query being asked — no second flag to raise.
  const [result, setResult] = useState<Result>({ key: "", items: [], total: 0, error: "" });
  const search = buildQuery(query);
  const loading = result.key !== search;

  useEffect(() => {
    // `active` is the sequencing guard: typing in the search box fires several
    // requests, and without it a slow early response could land after a fast
    // later one and put stale rows under a newer query.
    let active = true;
    void (async () => {
      const next = await fetchPage(search);
      if (active) setResult(next);
    })();
    return () => {
      active = false;
    };
  }, [search]);

  const reload = useCallback(async () => {
    setResult(await fetchPage(search));
  }, [search]);

  return { teachers: result.items, total: result.total, loading, error: result.error, reload };
}

/**
 * Branch options.
 *
 * Branches exist in this backend only as records imported from another CRM, so
 * an organization that has never run an import gets an empty list — and the form
 * says so, rather than offering a made-up branch.
 */
export function useBranches(): { branches: Branch[]; loaded: boolean } {
  const [branches, setBranches] = useState<Branch[]>([]);
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const rows = await api<Branch[]>("/teachers/branches");
        if (active) setBranches(rows);
      } catch {
        // Optional: the roster works without branch filtering.
      } finally {
        if (active) setLoaded(true);
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  return { branches, loaded };
}

/** Members that can be made responsible for a teacher. */
export function useManagers() {
  const { me, members, canReadMembers, byMembership } = useSession();
  return {
    canReadMembers,
    byMembership,
    myMembershipId: me?.membership_id ?? null,
    managers: [...members]
      .filter((member) => member.status !== "REMOVED")
      .sort((a, b) => (a.full_name || a.email).localeCompare(b.full_name || b.email, "ru")),
  };
}
