"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";

/* ==========================================================================
   Overlays: sheets, popovers and menus.

   Three behaviours are shared by every layer here and are the reason they live
   together: Escape dismisses only the topmost one, focus is trapped while a
   modal layer is open and restored to the trigger when it closes, and the body
   scroll lock is reference-counted so a popover opened from inside a sheet
   cannot unlock the page behind both of them.
   ========================================================================== */

const FOCUSABLE =
  'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';

let lockCount = 0;

function useBodyLock(active: boolean): void {
  useEffect(() => {
    if (!active) return;
    lockCount += 1;
    document.body.classList.add("ap-locked");
    return () => {
      lockCount -= 1;
      if (lockCount === 0) document.body.classList.remove("ap-locked");
    };
  }, [active]);
}

/** Keeps Tab inside `ref` and hands focus back to whatever had it before. */
function useFocusTrap(ref: React.RefObject<HTMLElement | null>, active: boolean): void {
  useEffect(() => {
    if (!active) return;
    const container = ref.current;
    if (!container) return;
    const restoreTo = document.activeElement as HTMLElement | null;

    // Prefer a real control; falling back to the container itself keeps the
    // dialog announced even when it holds nothing focusable yet (a loading card).
    const first = container.querySelector<HTMLElement>(FOCUSABLE);
    (first ?? container).focus({ preventScroll: true });

    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Tab") return;
      const items = Array.from(container!.querySelectorAll<HTMLElement>(FOCUSABLE)).filter(
        (item) => item.offsetParent !== null || item === document.activeElement,
      );
      if (items.length === 0) {
        event.preventDefault();
        return;
      }
      const edge = event.shiftKey ? items[0] : items[items.length - 1];
      if (document.activeElement === edge) {
        event.preventDefault();
        (event.shiftKey ? items[items.length - 1] : items[0]).focus();
      }
    }

    container.addEventListener("keydown", onKeyDown);
    return () => {
      container.removeEventListener("keydown", onKeyDown);
      restoreTo?.focus?.({ preventScroll: true });
    };
  }, [ref, active]);
}

type SheetProps = {
  /** `modal` centres on desktop; `panel` slides in from the right. Both become
   *  a bottom sheet on phones, which is where the gesture expectation is. */
  variant?: "modal" | "panel";
  title: string;
  /** Rendered under the title. Also becomes the dialog's accessible description. */
  subtitle?: string;
  onClose: () => void;
  /** Sticky footer. Omitted entirely when the sheet has no committing action. */
  footer?: React.ReactNode;
  /** Extra controls beside the close button — a status pill, a tab strip. */
  headerAside?: React.ReactNode;
  className?: string;
  /** Overrides the scrolling body's padding, for sheets that need a full-bleed
   *  element inside them (a sticky tab strip, an edge-to-edge list). */
  bodyClassName?: string;
  children: React.ReactNode;
};

/**
 * The one modal surface: add-client, filters on phones, broadcast, the client
 * detail panel. Sized by the caller through `className`; everything else —
 * scrim, blur, motion, focus, Escape, scroll containment — is fixed here so no
 * two dialogs in the app can behave differently.
 */
export function Sheet({
  variant = "modal",
  title,
  subtitle,
  onClose,
  footer,
  headerAside,
  className = "",
  bodyClassName = "px-5 py-4",
  children,
}: SheetProps) {
  const ref = useRef<HTMLDivElement>(null);
  const id = useId();
  useBodyLock(true);
  useFocusTrap(ref, true);

  const shell =
    variant === "panel"
      ? `ml-auto h-full w-full max-w-[520px] rounded-t-[20px] sm:rounded-none
         max-sm:mt-auto max-sm:h-[92dvh] sm:ap-side max-sm:ap-sheet sm:border-l sm:border-line`
      : `mx-auto w-full max-w-[560px] rounded-t-[20px] sm:my-auto sm:rounded-[20px]
         max-sm:mt-auto max-sm:max-h-[92dvh] sm:max-h-[86dvh] sm:border sm:border-line
         sm:ap-modal max-sm:ap-sheet`;

  return (
    <div
      className="ap-fade fixed inset-0 z-[80] flex bg-scrim backdrop-blur-[2px]"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-labelledby={`${id}-t`}
        aria-describedby={subtitle ? `${id}-d` : undefined}
        tabIndex={-1}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.stopPropagation();
            onClose();
          }
        }}
        className={`flex min-h-0 flex-col overflow-hidden bg-panel shadow-raised outline-none ${shell} ${className}`}
      >
        <header className="relative flex shrink-0 items-start gap-3 border-b border-line px-5 pb-3.5 pt-4 max-sm:pt-5">
          {/* The grab handle is decoration on desktop and an affordance on a
              phone, where the sheet is the bottom-sheet form. */}
          <span
            aria-hidden="true"
            className="absolute inset-x-0 top-2 mx-auto h-1 w-9 rounded-full bg-line-strong sm:hidden"
          />
          <div className="min-w-0 flex-1 pt-1 sm:pt-0">
            <h2 id={`${id}-t`} className="truncate text-[17px] font-semibold tracking-[-.01em] text-heading">
              {title}
            </h2>
            {subtitle && (
              <p id={`${id}-d`} className="mt-0.5 text-[12.5px] leading-snug text-muted">
                {subtitle}
              </p>
            )}
          </div>
          {headerAside}
          <button
            type="button"
            onClick={onClose}
            aria-label="Закрыть"
            className="-mr-1.5 -mt-0.5 grid h-8 w-8 shrink-0 place-items-center rounded-full text-muted transition-colors hover:bg-panel-hover hover:text-fg"
          >
            <svg viewBox="0 0 20 20" className="h-[18px] w-[18px]" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" aria-hidden="true">
              <path d="m6 6 8 8M14 6l-8 8" />
            </svg>
          </button>
        </header>

        <div className={`min-h-0 flex-1 overflow-y-auto overscroll-contain ${bodyClassName}`}>{children}</div>

        {footer && (
          <footer className="ap-safe-b flex shrink-0 items-center justify-end gap-2 border-t border-line bg-panel px-5 py-3.5">
            {footer}
          </footer>
        )}
      </div>
    </div>
  );
}

/**
 * The navigation drawer.
 *
 * Same contract as `Sheet` — trapped focus, Escape, scroll lock — but Escape is
 * bound at the document rather than on the panel: the drawer is opened from a
 * button that stays outside it, so a handler that waited for focus to land
 * inside would never fire.
 */
export function Drawer({
  label,
  onClose,
  children,
}: {
  label: string;
  onClose: () => void;
  children: React.ReactNode;
}) {
  const ref = useRef<HTMLElement>(null);
  useBodyLock(true);
  useFocusTrap(ref, true);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation();
        onClose();
      }
    }
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  return (
    <div className="ap-fade fixed inset-0 z-[85] bg-scrim md:hidden" role="presentation" onClick={onClose}>
      <aside
        ref={ref}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        onClick={(event) => event.stopPropagation()}
        className="ap-left ap-safe-t flex h-full w-[276px] max-w-[85vw] flex-col border-r border-line bg-panel shadow-raised outline-none"
      >
        {children}
      </aside>
    </div>
  );
}

type PopoverProps = {
  trigger: (props: { open: boolean; onClick: () => void; ref: React.Ref<HTMLButtonElement> }) => React.ReactNode;
  align?: "start" | "end";
  /** Below `sm`, dock to the bottom of the screen instead of floating. A filter
   *  panel is unusable as a 320px popover on a phone. */
  dock?: boolean;
  label: string;
  className?: string;
  children: (close: () => void) => React.ReactNode;
};

/**
 * An anchored popover in the macOS idiom: opens under its trigger, closes on
 * Escape, on an outside pointer-down, and on any scroll of the page beneath it.
 */
export function Popover({ trigger, align = "start", dock = false, label, className = "", children }: PopoverProps) {
  const [open, setOpen] = useState(false);
  const wrap = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(false);
  const close = useCallback(() => setOpen(false), []);

  // Focus goes back to the trigger on close — in an effect, so `close` itself
  // stays a plain state setter that can be handed to children during render.
  useEffect(() => {
    if (wasOpen.current && !open) button.current?.focus({ preventScroll: true });
    wasOpen.current = open;
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onDown(event: PointerEvent) {
      if (!wrap.current?.contains(event.target as Node)) setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation();
        close();
      }
    }
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open, close]);

  // Move focus in only after the panel exists, so keyboard users land inside it
  // rather than continuing past the trigger.
  useEffect(() => {
    if (open) panel.current?.querySelector<HTMLElement>(FOCUSABLE)?.focus({ preventScroll: true });
  }, [open]);

  return (
    <div ref={wrap} className="relative">
      {trigger({ open, onClick: () => setOpen((value) => !value), ref: button })}
      {open && (
        <div
          ref={panel}
          role="dialog"
          aria-label={label}
          style={{ ["--ap-origin" as string]: align === "end" ? "top right" : "top left" }}
          className={`ap-pop z-[75] overflow-hidden rounded-[14px] border border-line bg-panel shadow-pop
                      ${dock
                        ? "max-sm:ap-sheet max-sm:fixed max-sm:inset-x-0 max-sm:bottom-0 max-sm:z-[80] max-sm:max-h-[85dvh] max-sm:rounded-b-none max-sm:rounded-t-[20px] sm:absolute sm:top-[calc(100%+6px)]"
                        : "absolute top-[calc(100%+6px)]"}
                      ${align === "end" ? "sm:right-0" : "sm:left-0"} ${className}`}
        >
          {children(close)}
        </div>
      )}
    </div>
  );
}

export type MenuItem = {
  label: string;
  onSelect: () => void;
  icon?: React.ReactNode;
  /** Renders in the danger tone and, by convention, sits last. */
  danger?: boolean;
  disabled?: boolean;
  /** Why it is disabled — shown inline rather than as a tooltip nobody opens. */
  hint?: string;
};

/** A macOS action menu. Sections are separated by a hairline, not by a heading. */
export function Menu({
  items,
  label,
  align = "start",
  trigger,
}: {
  items: ReadonlyArray<MenuItem | "separator">;
  label: string;
  align?: "start" | "end";
  trigger: PopoverProps["trigger"];
}) {
  return (
    <Popover trigger={trigger} align={align} label={label} className="w-[248px] p-1.5">
      {(close) => (
        <ul className="flex flex-col">
          {items.map((item, index) =>
            item === "separator" ? (
              <li key={`sep-${index}`} aria-hidden="true" className="my-1.5 h-px bg-line" />
            ) : (
              <li key={item.label}>
                <button
                  type="button"
                  disabled={item.disabled}
                  onClick={() => {
                    close();
                    item.onSelect();
                  }}
                  className={`flex w-full items-center gap-2.5 rounded-[9px] px-2.5 py-[7px] text-left text-[13px]
                              transition-colors disabled:cursor-not-allowed disabled:opacity-40
                              ${item.danger ? "text-danger enabled:hover:bg-danger-soft" : "text-fg enabled:hover:bg-selected"}`}
                >
                  {item.icon && <span className="shrink-0 text-muted">{item.icon}</span>}
                  <span className="min-w-0 flex-1 truncate">{item.label}</span>
                  {item.hint && <span className="shrink-0 text-[11px] text-faint">{item.hint}</span>}
                </button>
              </li>
            ),
          )}
        </ul>
      )}
    </Popover>
  );
}
