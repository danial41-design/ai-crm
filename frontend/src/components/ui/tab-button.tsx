/** Shared pill tab: pipeline boards, analytics periods and settings scopes. */
export function TabButton({
  active,
  onClick,
  disabled = false,
  children,
}: {
  active: boolean;
  onClick: () => void;
  disabled?: boolean;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-pressed={active}
      className={`inline-flex items-center gap-2 rounded-[10px] border px-3 py-1.5 text-[12px] font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-45 ${
        active
          ? "border-selected-border bg-selected text-heading"
          : "border-line text-muted hover:bg-selected hover:text-fg"
      }`}
    >
      {children}
    </button>
  );
}
