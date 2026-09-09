"use client";

import { Check } from "lucide-react";
import { useState } from "react";
import { Avatar, Button, Checkbox, FIELD, Field } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import type { Branch, Member, Teacher, TeacherContact, TeacherStatus } from "@/lib/contracts";
import { TeacherContactsEditor, cleanContacts, emptyContact } from "./teacher-contacts-editor";
import { COLOR_SWATCHES, GENDERS, STATUSES } from "./model";

/* ==========================================================================
   Add / edit a teacher.

   One component in two modes, so the two forms cannot drift. Creating posts
   `/teachers`; editing patches `/teachers/{id}` with only what changed, except
   the contact list, which is sent whole — merging two orderings of an unkeyed
   list is guesswork, and the editor already holds the intended final state.
   ========================================================================== */

export function TeacherFormModal({
  mode,
  teacher,
  branches,
  branchesLoaded,
  managers,
  canReadMembers,
  onClose,
  onSaved,
}: {
  mode: "create" | "edit";
  teacher?: Teacher;
  branches: readonly Branch[];
  branchesLoaded: boolean;
  managers: readonly Member[];
  canReadMembers: boolean;
  onClose: () => void;
  onSaved: (teacher: Teacher, mode: "create" | "edit") => void;
}) {
  const editing = mode === "edit" && teacher !== undefined;

  const [fullName, setFullName] = useState(teacher?.full_name ?? "");
  const [birthDate, setBirthDate] = useState(teacher?.birth_date ?? "");
  const [gender, setGender] = useState(teacher?.gender ?? "");
  const [qualification, setQualification] = useState(teacher?.qualification ?? "");
  const [avatarUrl, setAvatarUrl] = useState(teacher?.avatar_url ?? "");
  const [hiredAt, setHiredAt] = useState(teacher?.hired_at ?? "");
  const [contacts, setContacts] = useState<TeacherContact[]>(
    teacher && teacher.contacts.length > 0 ? teacher.contacts.map((item) => ({ ...item })) : [emptyContact()],
  );
  const [managerId, setManagerId] = useState(teacher?.responsible_membership_id ?? "");
  // A single branch is preselected: with one option there is no choice to make,
  // and leaving it blank only invites a teacher filed under nothing.
  const [branchIds, setBranchIds] = useState<string[]>(
    teacher?.branch_ids ?? (branches.length === 1 ? [branches[0].id] : []),
  );
  const [color, setColor] = useState(teacher?.color ?? COLOR_SWATCHES[0].hex);
  const [status, setStatus] = useState<TeacherStatus>(teacher?.status ?? "ACTIVE");
  const [note, setNote] = useState(teacher?.note ?? "");

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const toggleBranch = (id: string, next: boolean) =>
    setBranchIds((current) => (next ? [...current, id] : current.filter((item) => item !== id)));

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    // The guard is the state flag, not the button's disabled attribute: Enter in
    // a text field submits too, and would otherwise create a second teacher.
    if (busy) return;
    if (!fullName.trim()) {
      setError("Укажите ФИО педагога.");
      return;
    }

    setBusy(true);
    setError("");
    try {
      const body = {
        full_name: fullName.trim(),
        birth_date: birthDate || null,
        gender: gender || null,
        qualification: qualification.trim() || null,
        avatar_url: avatarUrl.trim() || null,
        hired_at: hiredAt || null,
        note: note.trim() || null,
        responsible_membership_id: managerId || null,
        status,
        color: color || null,
        branch_ids: branchIds,
        contacts: cleanContacts(contacts),
      };
      const saved = editing
        ? await api<Teacher>(`/teachers/${teacher.id}`, { method: "PATCH", body: JSON.stringify(body) })
        : await api<Teacher>("/teachers", { method: "POST", body: JSON.stringify(body) });
      onSaved(saved, mode);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить педагога.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="contents">
      <Sheet
        title={editing ? "Редактировать педагога" : "Добавить педагога"}
        subtitle={
          editing
            ? "Изменения сразу отразятся в расписании и списке."
            : "Педагог появится в списке и станет доступен для назначения на уроки."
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
        <div className="space-y-5">
          <Section title="Основная информация">
            <div className="space-y-3.5">
              <Field label="ФИО *">
                <input
                  value={fullName}
                  onChange={(event) => setFullName(event.target.value)}
                  required
                  autoFocus
                  maxLength={240}
                  placeholder="Например, Иванова Мария Ивановна"
                  className={FIELD}
                />
              </Field>
              <div className="grid gap-3.5 sm:grid-cols-2">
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
              <Field label="Квалификация" hint="Что педагог ведёт: предмет, методика, категория.">
                <input
                  value={qualification}
                  onChange={(event) => setQualification(event.target.value)}
                  maxLength={240}
                  placeholder="Например, ABA-терапия, высшая категория"
                  className={FIELD}
                />
              </Field>
              <Field label="Фото" hint="Ссылка на изображение. Файлы этот продукт не хранит.">
                <div className="flex items-center gap-2.5">
                  <Avatar name={fullName || "?"} size={38} src={avatarUrl.trim() || null} />
                  <input
                    value={avatarUrl}
                    onChange={(event) => setAvatarUrl(event.target.value)}
                    type="url"
                    maxLength={1000}
                    placeholder="https://…"
                    className={FIELD}
                  />
                </div>
              </Field>
            </div>
          </Section>

          <Section title="Контакты" hint="Каналы, по которым с педагогом можно связаться.">
            <TeacherContactsEditor rows={contacts} onChange={setContacts} />
          </Section>

          <Section title="Работа">
            <div className="grid gap-3.5 sm:grid-cols-2">
              {canReadMembers && (
                <Field label="Ответственный">
                  <select value={managerId} onChange={(event) => setManagerId(event.target.value)} className={FIELD}>
                    <option value="">Не назначен</option>
                    {managers.map((member) => (
                      <option key={member.membership_id} value={member.membership_id}>
                        {member.full_name || member.email}
                      </option>
                    ))}
                  </select>
                </Field>
              )}
              <Field label="Дата приёма">
                <input
                  type="date"
                  value={hiredAt}
                  max={new Date().toISOString().slice(0, 10)}
                  onChange={(event) => setHiredAt(event.target.value)}
                  className={FIELD}
                />
              </Field>
              <Field label="Статус">
                <select
                  value={status}
                  onChange={(event) => setStatus(event.target.value as TeacherStatus)}
                  className={FIELD}
                >
                  {STATUSES.map((item) => (
                    <option key={item.value} value={item.value}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>

            <fieldset className="mt-3.5 min-w-0">
              <legend className="mb-1.5 text-[12px] font-medium text-muted">Филиалы</legend>
              {branches.length === 0 ? (
                <p className="rounded-[10px] border border-line bg-panel-subtle p-3 text-[12.5px] text-muted">
                  {branchesLoaded
                    ? "Филиалы появятся здесь после импорта из внешней CRM — в этой организации их пока нет."
                    : "Загружаем филиалы…"}
                </p>
              ) : (
                <ul className="flex flex-col gap-1">
                  {branches.map((branch) => (
                    <li key={branch.id}>
                      <label className="flex cursor-pointer items-center gap-2.5 rounded-[9px] px-2 py-[7px] text-[13px] text-fg transition-colors hover:bg-selected">
                        <Checkbox
                          checked={branchIds.includes(branch.id)}
                          onChange={(next) => toggleBranch(branch.id, next)}
                          label={branch.name}
                        />
                        {branch.name}
                      </label>
                    </li>
                  ))}
                </ul>
              )}
            </fieldset>

            <fieldset className="mt-3.5 min-w-0">
              <legend className="mb-1.5 text-[12px] font-medium text-muted">Цвет в расписании</legend>
              <div className="flex flex-wrap items-center gap-2">
                {COLOR_SWATCHES.map((swatch) => (
                  <button
                    key={swatch.hex}
                    type="button"
                    onClick={() => setColor(swatch.hex)}
                    aria-label={swatch.label}
                    aria-pressed={color.toUpperCase() === swatch.hex}
                    style={{ backgroundColor: swatch.hex }}
                    className={`grid h-8 w-8 place-items-center rounded-full text-white transition-transform
                                ${color.toUpperCase() === swatch.hex ? "ring-2 ring-[color:var(--solid)] ring-offset-2 ring-offset-[color:var(--panel)]" : "hover:scale-105"}`}
                  >
                    {color.toUpperCase() === swatch.hex && <Check size={15} strokeWidth={3} />}
                  </button>
                ))}
                <label className="ml-1 flex cursor-pointer items-center gap-2 text-[12.5px] text-muted">
                  <input
                    type="color"
                    value={color || "#0071E3"}
                    onChange={(event) => setColor(event.target.value.toUpperCase())}
                    aria-label="Свой цвет"
                    className="h-8 w-8 cursor-pointer rounded-full border border-line bg-panel p-0.5"
                  />
                  Свой
                </label>
              </div>
            </fieldset>
          </Section>

          <Section title="Примечание">
            <label className="block">
              <span className="sr-only">Примечание</span>
              <textarea
                value={note}
                onChange={(event) => setNote(event.target.value)}
                rows={3}
                maxLength={4000}
                placeholder="Добавьте информацию о педагоге"
                className={`${FIELD} resize-y`}
              />
            </label>
          </Section>

          {error && (
            <p role="alert" className="rounded-[10px] border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
              {error}
            </p>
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
