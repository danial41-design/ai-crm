"use client";

import { useCallback, useEffect, useState } from "react";
import { useSession } from "@/components/layout/session";
import { api } from "@/lib/api";
import type { Contact, Lead, Pipeline } from "@/lib/contracts";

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
  /** Lead-entity custom fields only; the filter panel builds itself from these. */
  customFields: CustomFieldDef[];
  loading: boolean;
  /** Non-empty only when the first load failed outright. */
  error: string;
  reload: () => Promise<void>;
};

/**
 * Everything the clients screen reads, in one place.
 *
 * Leads, pipelines and contacts are required and fail together — without them
 * there is no list to draw. Custom-field definitions are optional: an
 * organization that has none, or a role that may not read them, gets the list
 * without the extra filters rather than an error page.
 */
export function useClients(): ClientsData {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [contacts, setContacts] = useState<Contact[]>([]);
  const [pipelines, setPipelines] = useState<Pipeline[]>([]);
  const [customFields, setCustomFields] = useState<CustomFieldDef[]>([]);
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
        if (active) setCustomFields(all.filter((field) => field.entity_type === "lead" && field.active));
      } catch {
        // Optional enrichment: the list works without custom-field filters.
      }
    })();
    return () => {
      active = false;
    };
  }, []);

  return { leads, contacts, pipelines, customFields, loading, error, reload };
}

/** Members that can own a record, sorted for a picker. */
export function useOwners() {
  const { members, canReadMembers, byMembership } = useSession();
  return {
    canReadMembers,
    byMembership,
    owners: [...members]
      .filter((member) => member.status !== "REMOVED")
      .sort((a, b) => (a.full_name || a.email).localeCompare(b.full_name || b.email, "ru")),
  };
}
