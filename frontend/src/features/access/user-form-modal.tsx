"use client";

import { Copy, Eye, EyeOff, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Button, Checkbox, FIELD, Field } from "@/components/ui/controls";
import { Sheet } from "@/components/ui/overlay";
import { api } from "@/lib/api";
import { normalizePhone } from "@/lib/phone";
import type { AccessRole, AccessUser, Branch } from "@/lib/contracts";

/* ==========================================================================
   Добавить / редактировать сотрудника.

   One component, two modes. The password is only ever written, never read
   back: on creation it may be generated, and the generated value is shown once
   in the toast — after that the only route is a reset.
   ========================================================================== */

const GENDERS = [
  { value: "male", label: "Мужской" },
  { value: "female", label: "Женский" },
];

const STATUSES = [
  { value: "ACTIVE", label: "Активен" },
  { value: "INVITED", label: "Приглашён" },
  { value: "DISABLED", label: "Отключён" },
];

/** Same alphabet the server uses: no characters that look like each other when
 *  a password is read off one screen and typed into another. */
const ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";

function generatePassword(length = 14): string {
  const bytes = new Uint32Array(length);
  crypto.getRandomValues(bytes);
  return Array.from(bytes, (value) => ALPHABET[value % ALPHABET.length]).join("");
}

export function UserFormModal({
  mode,
  user,
  roles,
  branches,
  maxRank,
  onClose,
  onSaved,
}: {
  mode: "create" | "edit";
  user?: AccessUser;
  roles: readonly AccessRole[];
  branches: readonly Branch[];
  maxRank: number;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const editing = mode === "edit" && user !== undefined;
  // A role senior to the caller cannot be handed out; the server refuses it too.
  const assignable = roles.filter((role) => role.rank <= maxRank && role.is_active);

  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [email, setEmail] = useState(user?.email ?? "");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [roleId, setRoleId] = useState(user?.roles[0]?.id ?? assignable[0]?.id ?? "");
  const [gender, setGender] = useState(user?.gender ?? "");
  const [phone, setPhone] = useState(user?.phone ?? "");
  const [branchIds, setBranchIds] = useState<string[]>(
    user?.branch_ids ?? (branches.length === 1 ? [branches[0].id] : []),
  );
  const [status, setStatus] = useState(user?.status ?? "ACTIVE");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const toggleBranch = (id: string, next: boolean) =>
    setBranchIds((current) => (next ? [...current, id] : current.filter((item) => item !== id)));

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    if (!fullName.trim() || !email.trim() || !roleId) {
      setError("Заполните ФИО, e-mail и роль.");
      return;
    }
    if (password && password.length < 8) {
      setError("Пароль должен быть не короче 8 символов.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      if (editing) {
        await api(`/access/users/${user.membership_id}`, {
          method: "PATCH",
          body: JSON.stringify({
            full_name: fullName.trim(),
            email: email.trim().toLowerCase(),
            role_ids: [roleId],
            gender: gender || null,
            phone: phone ? normalizePhone(phone) : null,
            branch_ids: branchIds,
            status,
            ...(password ? { password } : {}),
          }),
        });
        onSaved(`«${fullName.trim()}» сохранён`);
      } else {
        const created = await api<AccessUser>("/access/users", {
          method: "POST",
          body: JSON.stringify({
            full_name: fullName.trim(),
            email: email.trim().toLowerCase(),
            role_ids: [roleId],
            gender: gender || null,
            phone: phone ? normalizePhone(phone) : null,
            branch_ids: branchIds,
            status,
            ...(password ? { password } : {}),
          }),
        });
        onSaved(
          created.generated_password
            ? `Сотрудник добавлен. Пароль: ${created.generated_password}`
            : "Сотрудник добавлен",
        );
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Не удалось сохранить сотрудника.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="contents">
      <Sheet
        title={editing ? "Редактировать пользователя" : "Добавить пользователя"}
        subtitle={
          editing
            ? "Изменения вступают в силу при следующем входе сотрудника."
            : "Сотрудник сможет войти в CRM по этому e-mail и паролю."
        }
        className="sm:max-w-[720px]"
        onClose={onClose}
        footer={
          <>
            <Button onClick={onClose}>Отмена</Button>
            <Button type="submit" variant="primary" busy={busy}>
              Сохранить
            </Button>
          </>
        }
      >
        <div className="space-y-5">
          <Section title="Учётная запись">
            <div className="space-y-3.5">
              <Field label="ФИО *">
                <input
                  value={fullName}
                  onChange={(event) => setFullName(event.target.value)}
                  required
                  autoFocus
                  maxLength={200}
                  placeholder="Например, Мария Иванова"
                  className={FIELD}
                />
              </Field>
              <div className="grid gap-3.5 sm:grid-cols-2">
                <Field label="E-mail *" hint="Используется для входа в CRM.">
                  <input
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    required
                    type="email"
                    maxLength={320}
                    placeholder="name@example.com"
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
                        onClick={() =>
                          setGender((current) => (current === option.value ? "" : option.value))
                        }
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

              <Field
                label={editing ? "Новый пароль" : "Пароль"}
                hint={
                  editing
                    ? "Оставьте пустым, чтобы не менять."
                    : "Оставьте пустым — сгенерируем и покажем один раз."
                }
              >
                <div className="flex items-center gap-2">
                  <input
                    value={password}
                    onChange={(event) => setPassword(event.target.value)}
                    type={showPassword ? "text" : "password"}
                    autoComplete="new-password"
                    maxLength={128}
                    placeholder="••••••••"
                    className={FIELD}
                  />
                  <IconButton
                    label={showPassword ? "Скрыть пароль" : "Показать пароль"}
                    onClick={() => setShowPassword((current) => !current)}
                  >
                    {showPassword ? <EyeOff size={15} strokeWidth={1.9} /> : <Eye size={15} strokeWidth={1.9} />}
                  </IconButton>
                  <IconButton
                    label="Сгенерировать пароль"
                    onClick={() => {
                      setPassword(generatePassword());
                      setShowPassword(true);
                    }}
                  >
                    <RefreshCw size={15} strokeWidth={1.9} />
                  </IconButton>
                  <IconButton
                    label="Скопировать пароль"
                    onClick={() => void navigator.clipboard?.writeText(password)}
                  >
                    <Copy size={15} strokeWidth={1.9} />
                  </IconButton>
                </div>
              </Field>

              <Field label="Телефон">
                <input
                  value={phone}
                  onChange={(event) => setPhone(event.target.value)}
                  onBlur={(event) => setPhone(normalizePhone(event.target.value))}
                  type="tel"
                  inputMode="tel"
                  maxLength={50}
                  placeholder="+7 701 000 00 00"
                  className={FIELD}
                />
              </Field>
            </div>
          </Section>

          <Section title="Доступ">
            <div className="grid gap-3.5 sm:grid-cols-2">
              <Field label="Роль *" hint="Определяет разделы и действия, доступные сотруднику.">
                <select
                  value={roleId}
                  onChange={(event) => setRoleId(event.target.value)}
                  required
                  className={FIELD}
                >
                  {assignable.length === 0 && <option value="">Нет доступных ролей</option>}
                  {assignable.map((role) => (
                    <option key={role.id} value={role.id}>
                      {role.name}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Статус">
                <select
                  value={status}
                  onChange={(event) => setStatus(event.target.value as AccessUser["status"])}
                  className={FIELD}
                >
                  {STATUSES.map((option) => (
                    <option key={option.value} value={option.value}>
                      {option.label}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
          </Section>

          <Section title="Филиалы">
            {branches.length === 0 ? (
              <p className="rounded-[10px] border border-line bg-panel-subtle p-3 text-[12.5px] text-muted">
                Филиалы появятся здесь после импорта из внешней CRM — в этой организации их пока нет.
              </p>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() =>
                    setBranchIds(
                      branchIds.length === branches.length ? [] : branches.map((item) => item.id),
                    )
                  }
                  className="mb-1 text-[12.5px] text-solid transition-colors hover:underline"
                >
                  {branchIds.length === branches.length ? "Снять все" : "Выбрать все"}
                </button>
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
              </>
            )}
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

function IconButton({
  label,
  onClick,
  children,
}: {
  label: string;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="grid h-[38px] w-[38px] shrink-0 place-items-center rounded-[10px] border border-line bg-panel text-muted transition-colors hover:bg-panel-hover hover:text-fg"
    >
      {children}
    </button>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="mb-2.5 text-[13px] font-semibold tracking-[-.01em] text-heading">{title}</h3>
      {children}
    </section>
  );
}
