"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";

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
function useFocusTrap(
  ref: React.RefObject<HTMLElement | null>,
  active: boolean,
): void {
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
      const items = Array.from(
        container!.querySelectorAll<HTMLElement>(FOCUSABLE),
      ).filter(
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
  // Set when the entrance animation is over, which is when the layer promotion
  // that animation needed stops being useful -- see `.ap-settled`.
  const [settled, setSettled] = useState(false);
  useBodyLock(true);
  useFocusTrap(ref, true);

  // `ap-enter-*` carries the breakpoint inside its own CSS rather than through a
  // Tailwind prefix, because a prefix on a hand-written class generates nothing.
  const shell =
    variant === "panel"
      ? `ml-auto h-full w-full max-w-[520px] rounded-t-[20px] sm:rounded-none
         max-sm:mt-auto max-sm:h-[92dvh] ap-enter-panel sm:border-l sm:border-line`
      : `mx-auto w-full max-w-[560px] rounded-t-[20px] sm:my-auto sm:rounded-[20px]
         max-sm:mt-auto max-sm:max-h-[92dvh] sm:max-h-[86dvh] sm:border sm:border-line
         ap-enter-modal`;

  return (
    // A plain tinted scrim, deliberately with no `backdrop-filter`. A filtered
    // backdrop covers the whole viewport and has to be re-evaluated against
    // whatever moves in front of it, which on Windows Chrome is enough to take
    // wheel scrolling inside the dialog off the compositor's fast path. The
    // blur was 2px and all but invisible against a 28% black tint, so it was
    // paying for nothing; the tint alone still separates the dialog from the
    // page behind it.
    <div
      className="ap-fade fixed inset-0 z-[80] flex bg-scrim"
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
        // Only this element's own animation counts. `animationend` bubbles, so
        // without the check a shimmer finishing somewhere in the body would
        // report the panel as settled before it had finished arriving.
        onAnimationEnd={(event) => {
          if (event.target === event.currentTarget) setSettled(true);
        }}
        className={`flex min-h-0 flex-col overflow-hidden bg-panel shadow-raised outline-none
                    ${shell} ${settled ? "ap-settled" : ""} ${className}`}
      >
        <header className="relative flex shrink-0 items-start gap-3 border-b border-line px-5 pb-3.5 pt-4 max-sm:pt-5">
          {/* The grab handle is decoration on desktop and an affordance on a
              phone, where the sheet is the bottom-sheet form. */}
          <span
            aria-hidden="true"
            className="absolute inset-x-0 top-2 mx-auto h-1 w-9 rounded-full bg-line-strong sm:hidden"
          />
          <div className="min-w-0 flex-1 pt-1 sm:pt-0">
            <h2
              id={`${id}-t`}
              className="truncate text-[17px] font-semibold tracking-[-.01em] text-heading"
            >
              {title}
            </h2>
            {subtitle && (
              <p
                id={`${id}-d`}
                className="mt-0.5 text-[12.5px] leading-snug text-muted"
              >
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
            <svg
              viewBox="0 0 20 20"
              className="h-[18px] w-[18px]"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              strokeLinecap="round"
              aria-hidden="true"
            >
              <path d="m6 6 8 8M14 6l-8 8" />
            </svg>
          </button>
        </header>

        {/* The dialog's only scroll container. Header and footer are flex
            siblings that do not scroll, so one wheel gesture moves exactly one
            thing, and `overscroll-contain` stops it handing off to the page. */}
        <div className={`ap-scroll min-h-0 flex-1 overflow-y-auto overscroll-contain ${bodyClassName}`}>
          {children}
        </div>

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
    <div
      className="ap-fade fixed inset-0 z-[85] bg-scrim md:hidden"
      role="presentation"
      onClick={onClose}
    >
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
  trigger: (props: {
    open: boolean;
    onClick: () => void;
    ref: React.Ref<HTMLButtonElement>;
  }) => React.ReactNode;
  align?: "start" | "end";
  /** Below `sm`, dock to the bottom of the screen instead of floating. A filter
   *  panel is unusable as a 320px popover on a phone. */
  dock?: boolean;
  label: string;
  className?: string;
  children: (close: () => void) => React.ReactNode;
};

/** Where an open panel sits, measured from the trigger when it opens. */
type Anchor = {
  top: number;
  bottom: number;
  left: number;
  right: number;
  docked: boolean;
};

/** Enough room for a short menu; below this the panel opens upwards instead. */
const MIN_ROOM = 220;
const GAP = 6;
const EDGE = 8;

/**
 * An anchored popover in the macOS idiom: opens under its trigger, closes on
 * Escape and on an outside pointer-down.
 *
 * The panel is rendered through a portal into `document.body` rather than next
 * to its trigger. Anchoring it in place looked simpler but made every popover a
 * hostage of its surroundings: the row menus in the client table sit inside a
 * frame that clips and scrolls, so an absolutely positioned panel was cut off
 * on the last row, and the table's own width leaked out to the page. A fixed,
 * portalled panel is measured against the viewport and belongs to no scroll
 * container, so neither can happen.
 */
export function Popover({
  trigger,
  align = "start",
  dock = false,
  label,
  className = "",
  children,
}: PopoverProps) {
  const [anchor, setAnchor] = useState<Anchor | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const wasOpen = useRef(false);
  const open = anchor !== null;
  const close = useCallback(() => setAnchor(null), []);

  const measure = useCallback((): Anchor | null => {
    const element = button.current;
    if (!element) return null;
    const rect = element.getBoundingClientRect();
    return {
      top: rect.top,
      bottom: rect.bottom,
      left: rect.left,
      right: rect.right,
      docked: dock && window.matchMedia("(max-width: 639px)").matches,
    };
  }, [dock]);

  // Focus goes back to the trigger on close — in an effect, so `close` itself
  // stays a plain state setter that can be handed to children during render.
  useEffect(() => {
    if (wasOpen.current && !open)
      button.current?.focus({ preventScroll: true });
    wasOpen.current = open;
  }, [open]);

  useEffect(() => {
    if (!open) return;
    function onDown(event: PointerEvent) {
      const target = event.target as Node;
      if (!panel.current?.contains(target) && !button.current?.contains(target))
        setAnchor(null);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.stopPropagation();
        setAnchor(null);
      }
    }
    // Re-measured rather than closed on scroll: the panel is fixed, so without
    // this it would stay behind while its trigger moved away underneath it.
    //
    // Coalesced to one measurement per frame. The listener is on the window in
    // the capture phase, so it hears every scroll in the document -- including
    // the one inside a dialog this popover was opened from. Measuring straight
    // from the handler meant a `getBoundingClientRect` and a React render on
    // every wheel tick, which is a forced layout in the middle of scrolling.
    let queued = 0;
    function reposition() {
      if (queued) return;
      queued = requestAnimationFrame(() => {
        queued = 0;
        setAnchor(measure());
      });
    }
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey, true);
    window.addEventListener("scroll", reposition, { capture: true, passive: true });
    window.addEventListener("resize", reposition, { passive: true });
    return () => {
      if (queued) cancelAnimationFrame(queued);
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey, true);
      window.removeEventListener("scroll", reposition, true);
      window.removeEventListener("resize", reposition);
    };
  }, [open, measure]);

  // Move focus in only after the panel exists, so keyboard users land inside it
  // rather than continuing past the trigger.
  useEffect(() => {
    if (open)
      panel.current
        ?.querySelector<HTMLElement>(FOCUSABLE)
        ?.focus({ preventScroll: true });
  }, [open]);

  let style: React.CSSProperties = {};
  if (anchor && !anchor.docked) {
    const below = window.innerHeight - anchor.bottom;
    const flip = below < MIN_ROOM && anchor.top > below;
    style = {
      position: "fixed",
      maxHeight: (flip ? anchor.top : below) - GAP - EDGE,
      ...(flip
        ? { bottom: window.innerHeight - anchor.top + GAP }
        : { top: anchor.bottom + GAP }),
      // Pinned to whichever edge the caller asked for, then clamped so a trigger
      // near the window edge cannot push the panel off it.
      ...(align === "end"
        ? { right: Math.max(EDGE, window.innerWidth - anchor.right) }
        : {
            left: Math.max(
              EDGE,
              Math.min(anchor.left, window.innerWidth - EDGE),
            ),
          }),
      ["--ap-origin" as string]: `${flip ? "bottom" : "top"} ${align === "end" ? "right" : "left"}`,
    };
  }

  return (
    <>
      {trigger({
        open,
        onClick: () => setAnchor((current) => (current ? null : measure())),
        ref: button,
      })}
      {anchor !== null &&
        createPortal(
          <div
            ref={panel}
            role="dialog"
            aria-label={label}
            style={style}
            onAnimationEnd={(event) => {
              // Same reason as the sheet: the layer was for the animation, and
              // the animation is over.
              if (event.target === event.currentTarget) event.currentTarget.classList.add("ap-settled");
            }}
            // Above the sheet scrim at z-80, not below it. A popover opened from
            // inside a dialog -- the template picker in the role editor, the
            // filter inside a mobile sheet -- was rendering behind the scrim and
            // reading as a button that did nothing. Nothing is lost by putting it
            // on top: the panel closes on any outside pointer-down, so it cannot
            // still be there when a sheet opens over it.
            // Above the sheet (80) and the drawer (85), below the toast (90).
            className={`ap-pop z-[88] flex flex-col overflow-hidden rounded-[14px] border border-line bg-panel shadow-pop
                        ${anchor.docked
                          ? "ap-sheet fixed inset-x-0 bottom-0 max-h-[85dvh] rounded-b-none rounded-t-[20px]"
                          : ""} ${className}`}
          >
            {children(close)}
          </div>,
          document.body,
        )}
    </>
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
    <Popover
      trigger={trigger}
      align={align}
      label={label}
      className="w-[248px] p-1.5"
    >
      {(close) => (
        // Scrolls inside the panel: `maxHeight` is set from the room below the
        // trigger, so a long menu near the bottom of the window still opens.
        <ul className="flex min-h-0 flex-col overflow-y-auto overscroll-contain">
          {items.map((item, index) =>
            item === "separator" ? (
              <li
                key={`sep-${index}`}
                aria-hidden="true"
                className="my-1.5 h-px bg-line"
              />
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
                  {item.icon && (
                    <span className="shrink-0 text-muted">{item.icon}</span>
                  )}
                  <span className="min-w-0 flex-1 truncate">{item.label}</span>
                  {item.hint && (
                    <span className="shrink-0 text-[11px] text-faint">
                      {item.hint}
                    </span>
                  )}
                </button>
              </li>
            ),
          )}
        </ul>
      )}
    </Popover>
  );
}
