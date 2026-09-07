"use client";

import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/layout/session";
import { api } from "@/lib/api";
import type { Company, Contact, Lead, Pipeline } from "@/lib/contracts";

/** A custom field definition as `/custom-fields` returns it (all columns). */
export type CustomFieldDef = {
  id: string;
  entity_type: string;
  key: string;
  name: string;
  field_type: string;
  required: boolean;
  config: { options?: string[] } & Record<string, unknown>;
  active: boolean;
};

export type ClientsData = {
  leads: Lead[];
  contacts: Contact[];
  pipelines: Pipeline[];
  /** Organizations a client can be filed under. Empty when the role cannot read them. */
  companies: Company[];
  /** Lead-entity custom fields only; the filter panel builds itself from these. */
  customFields: CustomFieldDef[];
  /** Contact-entity custom fields — rendered in the client form's extra section. */
  contactFields: CustomFieldDef[];
  loading: boolean;
  /** Non-empty only when the first load failed outright. */
  error: string;
  reload: () => Promise<void>;
};

/**
 * Everything the clients screen reads, in one place.
 *
 * Leads, pipelines and contacts are required and fail together — without them
 * there is no list to draw. Companies and custom-field definitions are optional:
 * an organization that has none, or a role that may not read them, gets the list
 * without those extras rather than an error page.
 */
export function useClients(): ClientsData {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [pipelines, setPipelines] = useState<Pipeline[]>([]);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [customFields, setCustomFields] = useState<CustomFieldDef[]>([]);
  const [contactFields, setContactFields] = useState<CustomFieldDef[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const reload = useCallback(async () => {
    const [nextLeads, nextPipelines, nextContacts] = await Promise.all([
      api<Lead[]>("/leads"),
      api<Pipeline[]>("/pipelines"),
      api<Contact[]>("/contacts"),
    ]);
    setLeads(nextLeads);
    setPipelines(nextPipelines);
    setContacts(nextContacts);
    setError("");
    // Best-effort, and deliberately after the required three have been committed:
    // a role without `companies.read` still gets a complete client list.
    try {
      setCompanies(await api<Company[]>("/companies"));
    } catch {
      setCompanies([]);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        await reload();
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить клиентов.");
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [reload]);

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const all = await api<CustomFieldDef[]>("/custom-fields");
        if (!active) return;
        setCustomFields(all.filter((field) => field.entity_type === "lead" && field.active));
        setContactFields(all.filter((field) => field.entity_type === "contact" && field.active));
      } catch {
        // Optional enrichment: the list works without custom-field filters.
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  return { leads, contacts, pipelines, companies, customFields, contactFields, loading, error, reload };
}

/** Members that can own a record, sorted for a picker. */
export function useOwners() {
  const { me, members, canReadMembers, byMembership } = useSession();
  return {
    canReadMembers,
    byMembership,
    /** Whose records the «Я ответственный» chip means. */
    myMembershipId: me?.membership_id ?? null,
    owners: [...members]
      .filter((member) => member.status !== "REMOVED")
      .sort((a, b) => (a.full_name || a.email).localeCompare(b.full_name || b.email, "ru")),
  };
}
