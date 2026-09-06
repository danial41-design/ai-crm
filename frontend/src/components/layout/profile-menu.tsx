"use client";

import { Building2, LogOut, Settings2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { Avatar } from "@/components/ui/controls";
import { Menu } from "@/components/ui/overlay";
import { logout } from "@/lib/api";
import { useSession } from "./session";

/** The toolbar's right edge: who is signed in, and the two things you do from there. */
export function ProfileMenu() {
  const router = useRouter();
  const { org, displayName, me } = useSession();
  const name = displayName || "Профиль";

  return (
    <Menu
      align="end"
      label="Профиль"
      items={[
        {
          label: org?.name ?? "Организация",
          icon: <Building2 size={15} strokeWidth={1.8} />,
          disabled: true,
          hint: org?.city,
          onSelect: () => {},
        },
        "separator",
        {
          label: "Настройки",
          icon: <Settings2 size={15} strokeWidth={1.8} />,
          onSelect: () => router.push("/settings"),
        },
        {
          label: "Выйти",
          icon: <LogOut size={15} strokeWidth={1.8} />,
          danger: true,
          onSelect: () => logout(router),
        },
      ]}
      trigger={({ open, onClick, ref }) => (
        <button
          ref={ref}
          type="button"
          onClick={onClick}
          aria-haspopup="dialog"
          aria-expanded={open}
          aria-label={displayName ? `Профиль: ${displayName}` : "Профиль"}
          title={me ? displayName || undefined : undefined}
          className={`grid h-[34px] w-[34px] shrink-0 place-items-center rounded-full transition-[box-shadow,background-color]
                      ${open ? "ring-2 ring-[var(--solid)] ring-offset-2 ring-offset-[var(--panel)]" : "hover:bg-selected"}`}
        >
          <Avatar name={name} size={30} />
        </button>
      )}
    />
  );
}
