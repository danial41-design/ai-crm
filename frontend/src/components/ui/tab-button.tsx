/** Shared pill tab: pipeline boards, analytics periods and settings scopes. */
export function TabButton({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-pressed={active}
      className={`inline-flex items-center gap-2 rounded-[10px] border px-3 py-1.5 text-[12px] font-semibold transition-colors ${
        active
          ? "border-selected-border bg-selected text-heading"
          : "border-line text-muted hover:bg-selected hover:text-fg"
      }`}
    >
      {children}
    </button>
  );
}
