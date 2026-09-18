"use client";

import { useEffect, useState } from "react";
import { useSession } from "@/components/layout/session";
import { Button, FIELD, Field } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { ApiError, api } from "@/lib/api";
import type { Company, Contact, Lead, Member, Stage } from "@/lib/contracts";
import {
  ClientContactsEditor,
  fromContact,
  toContactPayload,
  type ContactRow,
} from "./client-contacts-editor";
import type { ClientRow } from "./model";
import type { CustomFieldDef } from "./use-clients";

/* ==========================================================================
   Add / edit a client.

   One component, two modes. Creating posts `/leads/client`, which makes the
   contact and the funnel card in a single transaction. Editing patches the two
   records that actually hold the data — `/contacts/{id}` and `/leads/{id}` —
   and routes a stage change through the same confirmed move the board uses, so
   a change made here is as reviewable as a drag.

   There is no «Филиал» field: this backend has no branch entity. If an
   organization has defined one as a custom field it appears below, under
   «Дополнительные поля», like any other.
   ========================================================================== */

type Mode = "create" | "edit";

const GENDERS = [
  { value: "male", label: "Мужской" },
  { value: "female", label: "Женский" },
];

/** One custom field, rendered from its definition. */
function DynamicField({
  field,
  value,
  onChange,
}: {
  field: CustomFieldDef;
  value: unknown;
  onChange: (next: unknown) => void;
}) {
  const options = field.config.options ?? [];

  if (field.field_type === "boolean") {
    return (
      <Field label={field.name}>
        <select
          className={FIELD}
          value={value === true ? "true" : value === false ? "false" : ""}
          onChange={(event) => onChange(event.target.value === "" ? null : event.target.value === "true")}
        >
          <option value="">Не указано</option>
          <option value="true">Да</option>
          <option value="false">Нет</option>
        </select>
      </Field>
    );
  }

  if (field.field_type === "select") {
    return (
      <Field label={field.name}>
        <select
          className={FIELD}
          required={field.required}
          value={typeof value === "string" ? value : ""}
          onChange={(event) => onChange(event.target.value || null)}
        >
          <option value="">Не выбрано</option>
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </Field>
    );
  }

  if (field.field_type === "multi_select") {
    const picked = Array.isArray(value) ? (value as string[]) : [];
    return (
      <Field label={field.name} hint="Удерживайте Ctrl, чтобы выбрать несколько">
        <select
          multiple
          className={`${FIELD} min-h-[92px]`}
          value={picked}
          onChange={(event) =>
            onChange(Array.from(event.target.selectedOptions, (option) => option.value))
          }
        >
          {options.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
      </Field>
    );
  }

  const inputType =
    field.field_type === "number" ? "number" : field.field_type === "date" ? "date" : field.field_type === "datetime" ? "datetime-local" : "text";

  return (
    <Field label={field.name}>
      <input
        className={FIELD}
        type={inputType}
        required={field.required}
        value={value === null || value === undefined ? "" : String(value)}
        onChange={(event) => {
          const raw = event.target.value;
          if (raw === "") return onChange(null);
          onChange(field.field_type === "number" ? Number(raw) : raw);
        }}
      />
    </Field>
  );
}

/** Custom-field values that are still empty are omitted rather than sent as
 *  nulls, so an optional field never trips the backend's required check. */
function pruned(values: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(
    Object.entries(values).filter(([, value]) => {
      if (value === null || value === undefined || value === "") return false;
      return !(Array.isArray(value) && value.length === 0);
    }),
  );
}

export function ClientFormModal({
  mode,
  row,
  pipelineId,
  stages,
  owners,
  canReadMembers,
  companies,
  sources,
  leadFields,
  contactFields,
  onClose,
  onSaved,
  onOpenExisting,
  onRequestMove,
}: {
  mode: Mode;
  /** The client being edited. Ignored in `create` mode. */
  row?: ClientRow;
  pipelineId: string;
  stages: readonly Stage[];
  owners: readonly Member[];
  canReadMembers: boolean;
  companies: readonly Company[];
  sources: readonly string[];
  leadFields: readonly CustomFieldDef[];
  contactFields: readonly CustomFieldDef[];
  onClose: () => void;
  onSaved: () => void;
  /** Opens the existing tenant lead after duplicate-phone detection. */
  onOpenExisting: (leadId: string) => void;
  /** The confirmed stage-change path, shared with the board and the bulk bar. */
  onRequestMove: (leadId: string, stageId: string, version: number) => Promise<void>;
}) {
  const { org } = useSession();
  const editing = mode === "edit" && row !== undefined;
  const contact = editing ? row.contact : null;

  const [firstName, setFirstName] = useState(contact?.first_name ?? "");
  const [lastName, setLastName] = useState(contact?.last_name ?? "");
  const [birthDate, setBirthDate] = useState(contact?.birth_date ?? "");
  const [gender, setGender] = useState(contact?.gender ?? "");
  const [contactRows, setContactRows] = useState<ContactRow[]>(() => fromContact(contact));
  const [companyId, setCompanyId] = useState(contact?.company_id ?? "");
  const [isCompany, setIsCompany] = useState(Boolean(contact?.company_id));
  const [stageId, setStageId] = useState(editing ? row.lead.stage_id : (stages[0]?.id ?? ""));
  const [source, setSource] = useState(editing ? (row.lead.source ?? "") : "");
  const [ownerId, setOwnerId] = useState(editing ? (row.lead.responsible_membership_id ?? "") : "");
  const [amount, setAmount] = useState(editing && row.lead.estimated_value !== null ? String(row.lead.estimated_value) : "");
  const [notes, setNotes] = useState(editing ? (row.lead.notes ?? "") : "");
  // A new IFlow lead always enters the durable first-contact scheduler.  Keep
  // the choice in the creation form, rather than silently using the backend
  // default, so the operator understands whether it joins the tail or takes
  // the next available slot.
  const [firstTouchMode, setFirstTouchMode] = useState<"queue" | "now">("queue");
  const [queueTime, setQueueTime] = useState<string | null>(null);
  const [leadCustom, setLeadCustom] = useState<Record<string, unknown>>(editing ? { ...row.lead.custom_data } : {});
  const [contactCustom, setContactCustom] = useState<Record<string, unknown>>({ ...(contact?.custom_data ?? {}) });

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [duplicateLead, setDuplicateLead] = useState<{ id: string; title: string } | null>(null);

  const currency = (editing ? row.lead.currency : null) ?? org?.currency ?? "";
  const title = [lastName.trim(), firstName.trim()].filter(Boolean).join(" ").trim();

  useEffect(() => {
    if (editing || !stageId) return;
    let active = true;
    void api<{ scheduled_for: string }>(`/leads/first-touch-preview?stage_id=${encodeURIComponent(stageId)}`)
      .then((result) => {
        if (active) setQueueTime(result.scheduled_for);
      })
      .catch(() => {
        if (active) setQueueTime(null);
      });
    return () => {
      active = false;
    };
  }, [editing, stageId]);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!firstName.trim() || !stageId) return;
    if (isCompany && !companyId) {
      setError("Выберите организацию или переключите тип клиента на «Физ. лицо».");
      return;
    }

    const channels = toContactPayload(contactRows);
    const parsedAmount = amount.trim() === "" ? null : Number(amount.replace(",", "."));
    if (parsedAmount !== null && !Number.isFinite(parsedAmount)) {
      setError("Сумма должна быть числом.");
      return;
    }

    setBusy(true);
    setError("");
    setDuplicateLead(null);
    try {
      const contactBody = {
        first_name: firstName.trim(),
        last_name: lastName.trim() || null,
        ...channels,
        birth_date: birthDate || null,
        gender: gender || null,
        company_id: isCompany ? companyId : null,
        custom_data: pruned(contactCustom),
      };
      const leadBody = {
        title: title || firstName.trim(),
        source: source.trim() || null,
        notes: notes.trim() || null,
        estimated_value: parsedAmount,
        currency: parsedAmount === null ? null : currency || null,
        responsible_membership_id: ownerId || null,
        custom_data: pruned(leadCustom),
      };

      if (!editing) {
        await api("/leads/client", {
          method: "POST",
          body: JSON.stringify({
            contact: contactBody,
            lead: { ...leadBody, pipeline_id: pipelineId, stage_id: stageId },
            first_touch_mode: firstTouchMode,
          }),
        });
        onSaved();
        return;
      }

      // Contact first: it carries no version, so it cannot fail on a stale one
      // and leave the lead half-written.
      if (contact) {
        await api(`/contacts/${contact.id}`, {
          method: "PATCH",
          body: JSON.stringify({ values: contactBody, reason: "Изменено в карточке клиента" }),
        });
      }
      const created =
        !contact && (channels.phone || channels.email || channels.whatsapp)
          ? await api<Contact>("/contacts", { method: "POST", body: JSON.stringify(contactBody) })
          : null;

      const updated = await api<Lead>(`/leads/${row.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          ...leadBody,
          ...(created ? { contact_id: created.id } : {}),
          expected_version: row.lead.version,
        }),
      });

      // The stage moves last and through the confirmed path, using the version
      // the patch just returned rather than the one this form opened with.
      if (stageId !== row.lead.stage_id) {
        await onRequestMove(row.id, stageId, updated.version);
      }
      onSaved();
    } catch (reason) {
      if (reason instanceof ApiError && reason.status === 409 && reason.data && typeof reason.data === "object") {
        const detail = (reason.data as { detail?: unknown }).detail;
        if (detail && typeof detail === "object") {
          const payload = detail as { lead_id?: unknown; lead_title?: unknown };
          if (typeof payload.lead_id === "string") {
            setDuplicateLead({
              id: payload.lead_id,
              title: typeof payload.lead_title === "string" ? payload.lead_title : "существующего лида",
            });
          }
        }
      }
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить клиента.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="contents">
      <Sheet
        title={editing ? "Редактировать клиента" : "Добавить клиента"}
        subtitle={
          editing
            ? "Изменения применяются к карточке и контакту клиента."
            : "Карточка появится в воронке на выбранном этапе."
        }
        className="sm:max-w-[720px]"
        onClose={onClose}
        footer={
          <>
            <Button onClick={onClose}>Отмена</Button>
            <Button type="submit" variant="primary" busy={busy}>
              {editing ? "Сохранить изменения" : "Сохранить"}
            </Button>
          </>
        }
      >
        {/* `display: contents` on the form: the sheet keeps its own layout while
            the footer's submit button stays a descendant of the form, so Enter
            in any field submits and no `form=` cross-reference is needed. */}
        <div className="space-y-5">
          {editing ? (
            <>
          <Section title="Основная информация">
            <div className="grid gap-3.5 sm:grid-cols-2">
              <Field label="Фамилия">
                <input
                  value={lastName}
                  onChange={(event) => setLastName(event.target.value)}
                  maxLength={120}
                  placeholder="Иванов"
                  className={FIELD}
                />
              </Field>
              <Field label="Имя *">
                <input
                  value={firstName}
                  onChange={(event) => setFirstName(event.target.value)}
                  required
                  maxLength={120}
                  autoFocus
                  placeholder="Иван"
                  className={FIELD}
                />
              </Field>
              <Field label="Дата рождения">
                <input
                  type="date"
                  value={birthDate}
                  max={new Date().toISOString().slice(0, 10)}
                  onChange={(event) => setBirthDate(event.target.value)}
                  className={FIELD}
                />
              </Field>
              <fieldset className="min-w-0">
                <legend className="mb-1.5 text-[12px] font-medium text-muted">Пол</legend>
                <div className="flex gap-1.5">
                  {GENDERS.map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      aria-pressed={gender === option.value}
                      // Tapping the active choice clears it: gender is optional
                      // and there has to be a way back to "not stated".
                      onClick={() => setGender((current) => (current === option.value ? "" : option.value))}
                      className={`h-[38px] flex-1 rounded-[10px] border text-[13px] font-medium transition-colors
                                  ${gender === option.value
                                    ? "border-info-border bg-info-soft text-solid"
                                    : "border-line bg-panel-subtle text-muted hover:bg-panel-hover hover:text-fg"}`}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </fieldset>
            </div>
          </Section>

          <Section title="Контакты" hint="Каналы, по которым с клиентом можно связаться.">
            <ClientContactsEditor rows={contactRows} onChange={setContactRows} />
          </Section>

          <Section title="CRM">
            <div className="grid gap-3.5 sm:grid-cols-2">
              <fieldset className="min-w-0">
                <legend className="mb-1.5 text-[12px] font-medium text-muted">Тип клиента *</legend>
                <div className="flex gap-1.5">
                  {[
                    { value: false, label: "Физ. лицо" },
                    { value: true, label: "Юр. лицо" },
                  ].map((option) => (
                    <button
                      key={String(option.value)}
                      type="button"
                      aria-pressed={isCompany === option.value}
                      onClick={() => {
                        setIsCompany(option.value);
                        if (!option.value) setCompanyId("");
                      }}
                      className={`h-[38px] flex-1 rounded-[10px] border text-[13px] font-medium transition-colors
                                  ${isCompany === option.value
                                    ? "border-info-border bg-info-soft text-solid"
                                    : "border-line bg-panel-subtle text-muted hover:bg-panel-hover hover:text-fg"}`}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </fieldset>

              {isCompany && (
                <Field
                  label="Организация *"
                  hint={companies.length === 0 ? "В разделе «Юр. лица» пока нет организаций." : undefined}
                >
                  <select
                    value={companyId}
                    onChange={(event) => setCompanyId(event.target.value)}
                    required
                    className={FIELD}
                  >
                    <option value="">Выберите организацию</option>
                    {companies.map((company) => (
                      <option key={company.id} value={company.id}>
                        {company.name}
                      </option>
                    ))}
                  </select>
                </Field>
              )}

              <Field label="Статус (этап воронки) *">
                <select value={stageId} onChange={(event) => setStageId(event.target.value)} required className={FIELD}>
                  {stages.map((stage) => (
                    <option key={stage.id} value={stage.id}>
                      {stage.name}
                    </option>
                  ))}
                </select>
              </Field>

              <Field label="Источник">
                <input
                  value={source}
                  onChange={(event) => setSource(event.target.value)}
                  list="client-sources"
                  placeholder="instagram"
                  maxLength={120}
                  className={FIELD}
                />
                <datalist id="client-sources">
                  {sources.map((item) => (
                    <option key={item} value={item} />
                  ))}
                </datalist>
              </Field>

              {canReadMembers && (
                <Field label="Ответственный">
                  <select value={ownerId} onChange={(event) => setOwnerId(event.target.value)} className={FIELD}>
                    <option value="">Не назначен</option>
                    {owners.map((member) => (
                      <option key={member.membership_id} value={member.membership_id}>
                        {member.full_name || member.email}
                      </option>
                    ))}
                  </select>
                </Field>
              )}

              <Field label={`Сумма${currency ? `, ${currency}` : ""}`} hint="Ожидаемая сумма по клиенту.">
                <input
                  value={amount}
                  onChange={(event) => setAmount(event.target.value)}
                  inputMode="decimal"
                  placeholder="0"
                  className={FIELD}
                />
              </Field>
            </div>
          </Section>

          <Section title="Примечание">
            <label className="block">
              <span className="sr-only">Примечание</span>
              <textarea
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                rows={3}
                maxLength={4000}
                placeholder="Добавьте информацию о клиенте"
                className={`${FIELD} resize-y`}
              />
            </label>
          </Section>
            </>
          ) : (
            <>
              <Section
                title="Клиент"
                hint="Укажите то, что известно сейчас. Остальные данные можно дополнить после ответа клиента или импорта."
              >
                <Field label="Имя или название компании *">
                  <input
                    value={firstName}
                    onChange={(event) => setFirstName(event.target.value)}
                    required
                    maxLength={120}
                    autoFocus
                    placeholder="Иван Иванов или ТОО «Компания»"
                    className={FIELD}
                  />
                </Field>
              </Section>

              <Section title="Контакты" hint="Номер WhatsApp нужен ИИ для первого касания.">
                <ClientContactsEditor rows={contactRows} onChange={setContactRows} />
              </Section>

              <Section title="Воронка">
                <div className="grid gap-3.5 sm:grid-cols-2">
                  <Field label="Этап *">
                    <select
                      value={stageId}
                      onChange={(event) => setStageId(event.target.value)}
                      required
                      className={FIELD}
                    >
                      {stages.map((stage) => (
                        <option key={stage.id} value={stage.id}>
                          {stage.name}
                        </option>
                      ))}
                    </select>
                  </Field>

                  <Field label="Источник">
                    <input
                      value={source}
                      onChange={(event) => setSource(event.target.value)}
                      list="client-sources"
                      placeholder="Импорт, сайт, Instagram"
                      maxLength={120}
                      className={FIELD}
                    />
                    <datalist id="client-sources">
                      {sources.map((item) => (
                        <option key={item} value={item} />
                      ))}
                    </datalist>
                  </Field>
                </div>
              </Section>

              <Section
                title="Первое касание"
                hint="Выберите, как ИИ добавит нового лида в общую очередь."
              >
                <div className="space-y-2 rounded-xl border border-line bg-subtle p-3">
                  <label className="flex cursor-pointer items-start gap-2 rounded-lg p-1 text-[13px] text-fg">
                    <input
                      type="radio"
                      name="first_touch_mode"
                      value="queue"
                      checked={firstTouchMode === "queue"}
                      onChange={() => setFirstTouchMode("queue")}
                    />
                    <span>
                      <b className="font-semibold">Поставить в очередь</b>
                      <span className="mt-0.5 block text-[11px] text-muted">
                        {queueTime
                          ? `Первое касание: ${new Date(queueTime).toLocaleString("ru-RU")}`
                          : "Рассчитываем ближайший свободный слот…"}
                      </span>
                    </span>
                  </label>
                  <label className="flex cursor-pointer items-start gap-2 rounded-lg p-1 text-[13px] text-fg">
                    <input
                      type="radio"
                      name="first_touch_mode"
                      value="now"
                      checked={firstTouchMode === "now"}
                      onChange={() => setFirstTouchMode("now")}
                    />
                    <span>
                      <b className="font-semibold">Каснуться сейчас</b>
                      <span className="mt-0.5 block text-[11px] text-muted">
                        Лид займёт следующий слот, а остальные касания сдвинутся без коллизий.
                      </span>
                    </span>
                  </label>
                </div>
              </Section>

              <Section title="Примечание" hint="Например: ОКЭД, сфера бизнеса или важные детали для ИИ.">
                <label className="block">
                  <span className="sr-only">Примечание</span>
                  <textarea
                    value={notes}
                    onChange={(event) => setNotes(event.target.value)}
                    rows={3}
                    maxLength={4000}
                    placeholder="Чем занимается компания, откуда пришёл лид, что уже известно"
                    className={`${FIELD} resize-y`}
                  />
                </label>
              </Section>
            </>
          )}

          {(leadFields.length > 0 || contactFields.length > 0) && (
            <Section title="Дополнительные поля">
              <div className="grid gap-3.5 sm:grid-cols-2">
                {contactFields.map((field) => (
                  <DynamicField
                    key={`contact-${field.key}`}
                    field={field}
                    value={contactCustom[field.key]}
                    onChange={(next) => setContactCustom((current) => ({ ...current, [field.key]: next }))}
                  />
                ))}
                {leadFields.map((field) => (
                  <DynamicField
                    key={`lead-${field.key}`}
                    field={field}
                    value={leadCustom[field.key]}
                    onChange={(next) => setLeadCustom((current) => ({ ...current, [field.key]: next }))}
                  />
                ))}
              </div>
            </Section>
          )}

          {error && (
            <p role="alert" className="rounded-[10px] border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
              {error}
            </p>
          )}
          {duplicateLead && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-[10px] border border-info-border bg-info-soft p-3 text-[13px] text-fg">
              <span>Номер уже прикреплён к карточке «{duplicateLead.title}».</span>
              <Button size="sm" variant="primary" onClick={() => onOpenExisting(duplicateLead.id)}>
                Открыть карточку
              </Button>
            </div>
          )}
        </div>
      </Sheet>
    </form>
  );
}

function Section({ title, hint, children }: { title: string; hint?: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-2.5 text-[13px] font-semibold tracking-[-.01em] text-heading">{title}</h3>
      {hint && <p className="-mt-1.5 mb-2.5 text-[12px] text-faint">{hint}</p>}
      {children}
    </section>
  );
}
