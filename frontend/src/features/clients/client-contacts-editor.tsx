"use client";

import { Plus, X } from "lucide-react";
import { FIELD } from "@/components/ui/controls";
import { normalizePhone } from "./model";

/* ==========================================================================
   The contacts block of the client form.

   AlfaCRM's version is an open list of arbitrary rows. This backend stores
   channels as named columns on `contacts` — phone, whatsapp, email, telegram,
   instagram — so the editor is a list whose *types* are the columns that exist.
   Each channel can therefore appear at most once, which is a property of the
   storage, not an arbitrary limit: two "mobile" rows would have nowhere to go.
   ========================================================================== */

export type Channel = "phone" | "whatsapp" | "email" | "telegram" | "instagram";

export const CHANNELS: ReadonlyArray<{
  value: Channel;
  label: string;
  type: string;
  placeholder: string;
  maxLength: number;
}> = [
  { value: "phone", label: "Мобильный", type: "tel", placeholder: "+7 701 000 00 00", maxLength: 50 },
  { value: "whatsapp", label: "WhatsApp", type: "tel", placeholder: "+7 701 000 00 00", maxLength: 50 },
  { value: "email", label: "Email", type: "email", placeholder: "name@example.com", maxLength: 320 },
  { value: "telegram", label: "Telegram", type: "text", placeholder: "@username", maxLength: 120 },
  { value: "instagram", label: "Instagram", type: "text", placeholder: "@username", maxLength: 120 },
];

export type ContactRow = { channel: Channel; value: string };

/** Phone-shaped channels are stored in one format so the same person cannot be
 *  created twice as "+7 701…" and "8701…". */
const PHONE_CHANNELS = new Set<Channel>(["phone", "whatsapp"]);

/** The editor's rows as the API wants them: one key per channel column. */
export function toContactPayload(rows: readonly ContactRow[]): Record<Channel, string | null> {
  const result = Object.fromEntries(CHANNELS.map((c) => [c.value, null])) as Record<Channel, string | null>;
  for (const row of rows) {
    const value = row.value.trim();
    if (!value) continue;
    result[row.channel] = PHONE_CHANNELS.has(row.channel) ? normalizePhone(value) : value;
  }
  return result;
}

/** Existing contact columns back into editor rows, empty ones dropped. */
export function fromContact(contact: Partial<Record<Channel, string | null>> | null): ContactRow[] {
  const rows = CHANNELS.map((channel) => ({ channel: channel.value, value: contact?.[channel.value] ?? "" })).filter(
    (row) => row.value,
  ) as ContactRow[];
  // A client with nothing on file still needs one empty row to type into.
  return rows.length > 0 ? rows : [{ channel: "phone", value: "" }];
}

export function ClientContactsEditor({
  rows,
  onChange,
}: {
  rows: readonly ContactRow[];
  onChange: (next: ContactRow[]) => void;
}) {
  const used = new Set(rows.map((row) => row.channel));
  const free = CHANNELS.filter((channel) => !used.has(channel.value));

  const update = (index: number, patch: Partial<ContactRow>) =>
    onChange(rows.map((row, position) => (position === index ? { ...row, ...patch } : row)));

  return (
    <div className="space-y-2">
      {rows.map((row, index) => {
        const meta = CHANNELS.find((channel) => channel.value === row.channel)!;
        return (
          <div key={row.channel} className="flex items-start gap-2">
            <label className="w-[124px] shrink-0 sm:w-[136px]">
              <span className="sr-only">Тип контакта</span>
              <select
                value={row.channel}
                onChange={(event) => update(index, { channel: event.target.value as Channel })}
                className={FIELD}
              >
                {/* Its own type stays listed; every other taken one is not offered. */}
                {CHANNELS.filter((channel) => channel.value === row.channel || !used.has(channel.value)).map(
                  (channel) => (
                    <option key={channel.value} value={channel.value}>
                      {channel.label}
                    </option>
                  ),
                )}
              </select>
            </label>

            <label className="min-w-0 flex-1">
              <span className="sr-only">{meta.label}</span>
              <input
                value={row.value}
                onChange={(event) => update(index, { value: event.target.value })}
                onBlur={(event) =>
                  PHONE_CHANNELS.has(row.channel) && update(index, { value: normalizePhone(event.target.value) })
                }
                type={meta.type}
                inputMode={meta.type === "tel" ? "tel" : undefined}
                placeholder={meta.placeholder}
                maxLength={meta.maxLength}
                className={FIELD}
              />
            </label>

            <button
              type="button"
              onClick={() => onChange(rows.filter((_, position) => position !== index))}
              disabled={rows.length === 1}
              aria-label={`Удалить: ${meta.label}`}
              className="mt-[3px] grid h-[34px] w-[34px] shrink-0 place-items-center rounded-[9px] text-muted
                         transition-colors hover:bg-danger-soft hover:text-danger
                         disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-muted"
            >
              <X size={16} strokeWidth={2} />
            </button>
          </div>
        );
      })}

      {free.length > 0 && (
        <button
          type="button"
          onClick={() => onChange([...rows, { channel: free[0].value, value: "" }])}
          className="inline-flex items-center gap-1.5 rounded-[8px] py-1 text-[12.5px] font-medium text-solid transition-colors hover:underline"
        >
          <Plus size={14} strokeWidth={2.2} />
          Добавить контакт
        </button>
      )}
    </div>
  );
}
