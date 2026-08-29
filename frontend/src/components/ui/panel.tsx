/** The workspace surface: every card, column wrapper and empty state sits on it. */
export function Panel({
  className = "",
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={`rounded-2xl border border-line bg-panel shadow-panel ${className}`}>
      {children}
    </div>
  );
}
