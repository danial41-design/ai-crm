"use client";

import { CalendarDays, Pencil } from "lucide-react";
import { useEffect, useState } from "react";
import { shortName } from "@/components/layout/session";
import { Avatar, Button, Pill, Skeleton } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import { formatPhone } from "@/lib/phone";
import type { Branch, Member, TeacherDetail } from "@/lib/contracts";
import { ageFrom, contactLabel, formatAge, formatDate, genderShort, statusOf } from "./model";

/* ==========================================================================
   The teacher card.

   A right-hand panel rather than a page, matching the client card — the roster
   stays behind it, so opening one teacher does not lose the list position.

   Everything shown is fetched. Sections the backend has no data for say so
   rather than showing an invented figure: this product has no groups, no
   student enrolment and no attendance statistics, and a card that implied
   otherwise would be worse than one that admits it.
   ========================================================================== */

export function TeacherProfile({
  teacherId,
  branches,
  byMembership,
  onClose,
  onEdit,
}: {
  teacherId: string;
  branches: readonly Branch[];
  byMembership: Map<string, Member>;
  onClose: () => void;
  onEdit: (teacher: TeacherDetail) => void;
}) {
  const [teacher, setTeacher] = useState<TeacherDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    void (async () => {
      try {
        const detail = await api<TeacherDetail>(`/teachers/${teacherId}`);
        if (active) setTeacher(detail);
      } catch (reason) {
        if (active) setError(reason instanceof Error ? reason.message : "Не удалось загрузить карточку.");
      }
    })();
    return () => {
      active = false;
    };
  }, [teacherId]);

  const status = teacher ? statusOf(teacher.status) : null;
  const owner = teacher?.responsible_membership_id
    ? byMembership.get(teacher.responsible_membership_id)
    : undefined;
  const age = ageFrom(teacher?.birth_date);

  return (
    <Sheet
      variant="panel"
      title={teacher?.full_name ?? "Карточка педагога"}
      subtitle={teacher ? undefined : "Загружаем данные…"}
      onClose={onClose}
      footer={
        teacher ? (
          <Button variant="primary" onClick={() => onEdit(teacher)}>
            <Pencil size={14} strokeWidth={1.9} />
            Редактировать
          </Button>
        ) : undefined
      }
    >
      {error ? (
        <p role="alert" className="rounded-[10px] border border-danger-border bg-danger-soft p-3 text-[13px] text-danger">
          {error}
        </p>
      ) : !teacher ? (
        <div className="space-y-3">
          <Skeleton className="h-[56px] w-[56px] rounded-full" />
          <Skeleton className="h-4 w-2/3" />
          <Skeleton className="h-3 w-1/2" />
          <Skeleton className="h-24 w-full rounded-[12px]" />
        </div>
      ) : (
        <div className="space-y-5">
          <header className="flex items-center gap-3">
            <span className="relative">
              <Avatar name={teacher.full_name} size={56} src={teacher.avatar_url} />
              {teacher.color && (
                <span
                  aria-hidden="true"
                  style={{ backgroundColor: teacher.color }}
                  className="absolute -bottom-0.5 -right-0.5 h-4 w-4 rounded-full border-2 border-[color:var(--panel)]"
                />
              )}
            </span>
            <div className="min-w-0">
              <h3 className="truncate text-[16px] font-semibold tracking-[-.01em] text-heading">
                {teacher.full_name}
              </h3>
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                {status && <Pill tone={status.tone}>{status.label}</Pill>}
                {teacher.external_source && <Pill tone="quiet">из {teacher.external_source}</Pill>}
              </div>
            </div>
          </header>

          <Block title="Контакты">
            {teacher.contacts.length === 0 ? (
              <p className="text-[13px] text-faint">Контакты не указаны.</p>
            ) : (
              <ul className="flex flex-col gap-2">
                {teacher.contacts.map((contact, index) => (
                  <li key={contact.id ?? index} className="flex items-baseline justify-between gap-3">
                    <span className="shrink-0 text-[12px] text-muted">{contactLabel(contact.kind)}</span>
                    <span className="min-w-0 flex-1 truncate text-right text-[13px] text-fg">
                      {contact.kind === "email" || contact.kind === "telegram"
                        ? contact.value
                        : formatPhone(contact.value)}
                      {contact.note && <span className="ml-1.5 text-[12px] text-faint">({contact.note})</span>}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Block>

          <Block title="Основное">
            <dl className="flex flex-col gap-2 text-[13px]">
              <Row label="Дата рождения">
                {formatDate(teacher.birth_date)}
                {age !== null && <span className="ml-1.5 text-faint">· {formatAge(age)}</span>}
              </Row>
              <Row label="Пол">{genderShort(teacher.gender)}</Row>
              <Row label="Квалификация">{teacher.qualification || "—"}</Row>
              <Row label="Дата приёма">{formatDate(teacher.hired_at)}</Row>
              <Row label="Ответственный">{owner ? shortName(owner) : "Не назначен"}</Row>
              <Row label="Филиалы">
                {teacher.branch_ids.length === 0
                  ? "—"
                  : teacher.branch_ids
                      .map((id) => branches.find((branch) => branch.id === id)?.name ?? `#${id}`)
                      .join(", ")}
              </Row>
              <Row label="Добавлен">{formatDate(teacher.created_at)}</Row>
            </dl>
          </Block>

          {teacher.note && (
            <Block title="Примечание">
              <p className="whitespace-pre-wrap text-[13px] leading-relaxed text-fg">{teacher.note}</p>
            </Block>
          )}

          <Block title="Ближайшие уроки">
            {teacher.upcoming_lessons.length === 0 ? (
              <p className="text-[13px] text-faint">
                На ближайший месяц занятий нет. Урок появится здесь, когда педагога назначат на него в разделе «Уроки».
              </p>
            ) : (
              <ul className="flex flex-col gap-2">
                {teacher.upcoming_lessons.map((lesson) => (
                  <li
                    key={lesson.id}
                    className="flex items-start gap-2.5 rounded-[10px] border border-line bg-panel-subtle p-2.5"
                  >
                    <CalendarDays size={15} strokeWidth={1.8} className="mt-0.5 shrink-0 text-muted" />
                    <span className="min-w-0 flex-1">
                      <span className="block truncate text-[13px] font-medium text-heading">{lesson.name}</span>
                      <span className="block text-[12px] text-muted">
                        {formatDate(lesson.lesson_date)} · {lesson.time_from}–{lesson.time_to}
                        {lesson.room_name && ` · ${lesson.room_name}`}
                      </span>
                      {lesson.group_names.length > 0 && (
                        <span className="block truncate text-[12px] text-faint">
                          {lesson.group_names.join(", ")}
                        </span>
                      )}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Block>
        </div>
      )}
    </Sheet>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h4 className="mb-2 text-[12px] font-semibold uppercase tracking-[.04em] text-faint">{title}</h4>
      {children}
    </section>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="shrink-0 text-[12px] text-muted">{label}</dt>
      <dd className="min-w-0 flex-1 truncate text-right text-fg">{children}</dd>
    </div>
  );
}
