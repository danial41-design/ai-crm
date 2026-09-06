"use client";

import { useState } from "react";
import { Button, FIELD, Field } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import type { Member, Stage } from "@/lib/contracts";

/**
 * Creating a client creates a lead and, when any contact detail is given, the
 * contact behind it — one request, `POST /leads/client`, exactly as the board
 * has always done it. Nothing new is stored: every field below maps onto a
 * column the API already accepts.
 */
export function AddClientSheet({
  pipelineId,
  stages,
  owners,
  canReadMembers,
  sources,
  onClose,
  onCreated,
}: {
  pipelineId: string;
  stages: readonly Stage[];
  owners: readonly Member[];
  canReadMembers: boolean;
  sources: readonly string[];
  onClose: () => void;
  onCreated: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    const read = (name: string) => String(form.get(name) ?? "").trim();
    const firstName = read("first_name");
    const lastName = read("last_name");
    const stageId = read("stage_id");
    if (!firstName || !stageId) return;

    const phone = read("phone");
    const owner = read("responsible_membership_id");
    const source = read("source");
    const notes = read("notes");
    const email = read("email");

    setBusy(true);
    setError("");
    try {
      await api("/leads/client", {
        method: "POST",
        body: JSON.stringify({
          contact: {
            first_name: firstName,
            last_name: lastName || null,
            phone: phone || null,
            email: email || null,
            // The number entered here is the one the operator intends to write
            // to, so it doubles as the WhatsApp handle until the card says otherwise.
            whatsapp: phone || null,
          },
          lead: {
            title: [firstName, lastName].filter(Boolean).join(" "),
            pipeline_id: pipelineId,
            stage_id: stageId,
            ...(owner ? { responsible_membership_id: owner } : {}),
            ...(source ? { source } : {}),
            ...(notes ? { notes } : {}),
          },
        }),
      });
      onCreated();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Клиента не удалось создать.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="contents">
      <Sheet
        title="Новый клиент"
        subtitle="Карточка появится в воронке на выбранном этапе."
        onClose={onClose}
        footer={
          <>
            <Button onClick={onClose}>Отмена</Button>
            <Button type="submit" variant="primary" busy={busy}>
              Создать клиента
            </Button>
          </>
        }
      >
        {/* `display: contents` on the form: the sheet keeps its own layout while
            the footer's submit button stays a descendant of the form, so Enter
            in any field submits and no `form=` cross-reference is needed. */}
        <div className="space-y-3.5">
          <div className="grid gap-3.5 sm:grid-cols-2">
            <Field label="Имя">
              <input name="first_name" required maxLength={120} autoFocus className={FIELD} />
            </Field>
            <Field label="Фамилия">
              <input name="last_name" maxLength={120} className={FIELD} />
            </Field>
            <Field label="Телефон" hint="Нужен, чтобы писать клиенту из «Сообщений».">
              <input name="phone" type="tel" placeholder="+7 701 000 00 00" maxLength={50} className={FIELD} />
            </Field>
            <Field label="Email">
              <input name="email" type="email" maxLength={320} className={FIELD} />
            </Field>
            <Field label="Этап воронки">
              <select name="stage_id" required defaultValue={stages[0]?.id} className={FIELD}>
                {stages.map((stage) => (
                  <option key={stage.id} value={stage.id}>
                    {stage.name}
                  </option>
                ))}
              </select>
            </Field>
            {canReadMembers && (
              <Field label="Ответственный">
                <select name="responsible_membership_id" defaultValue="" className={FIELD}>
                  <option value="">Не назначен</option>
                  {owners.map((member) => (
                    <option key={member.membership_id} value={member.membership_id}>
                      {member.full_name || member.email}
                    </option>
                  ))}
                </select>
              </Field>
            )}
          </div>

          <Field label="Источник">
            <input name="source" list="client-sources" placeholder="instagram" maxLength={120} className={FIELD} />
          </Field>
          <datalist id="client-sources">
            {sources.map((source) => (
              <option key={source} value={source} />
            ))}
          </datalist>

          <Field label="Комментарий">
            <textarea
              name="notes"
              rows={3}
              maxLength={4000}
              placeholder="Что важно помнить о клиенте"
              className={`${FIELD} resize-y`}
            />
          </Field>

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
