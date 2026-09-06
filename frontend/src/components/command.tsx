"use client";

import { Command } from "cmdk";
import { Bot, PanelRight, Search, X } from "lucide-react";
import { useEffect, useState } from "react";
import { AIAssistant } from "@/features/ai-assistant/ai-assistant";

const EXAMPLES = [
  "Покажи мои горячие лиды",
  "Переведи Иванова в Переговоры",
  "Создай воронку для агентства недвижимости",
  "Почему продажи упали в этом месяце?",
];

/**
 * Cmd/Ctrl+K palette plus the AI sidebar it hands the command over to.
 *
 * The panel is controlled by the workspace shell because the «ИИ» entry in the
 * navigation rail opens the same surface; two independent copies of that state
 * would let the rail and the toolbar disagree about whether AI is open.
 */
export function AICommand({
  panelOpen: sidebar,
  onPanelOpenChange: setSidebar,
}: {
  panelOpen: boolean;
  onPanelOpenChange: (open: boolean) => void;
}) {
  const [palette, setPalette] = useState(false);
  const [draft, setDraft] = useState("");

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPalette((open) => !open);
        return;
      }
      // Escape dismisses the topmost layer only, so it never closes the sidebar
      // out from under an open palette.
      if (event.key === "Escape") {
        if (palette) setPalette(false);
        else setSidebar(false);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [palette, setSidebar]);

  function choose(value: string) {
    setDraft(value);
    setPalette(false);
    setSidebar(true);
  }

  return (
    <>
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={() => setPalette(true)}
          title="Палитра команд"
          className="hidden h-[34px] items-center gap-2 rounded-[10px] border border-line bg-panel-subtle px-2.5 text-[12.5px] text-muted transition-colors hover:bg-panel-hover hover:text-fg xl:flex"
        >
          <Search size={15} strokeWidth={1.8} />
          Команда
          <kbd className="rounded-[5px] border border-line px-1 font-sans text-[10.5px] leading-[15px] text-faint">
            ⌘K
          </kbd>
        </button>
        <button
          type="button"
          onClick={() => setSidebar(true)}
          aria-label="Открыть AI-ассистента"
          className="flex h-[34px] shrink-0 items-center gap-1.5 rounded-[10px] bg-solid px-3 text-[12.5px] font-medium text-solid-fg shadow-panel transition-colors hover:bg-solid-hover"
        >
          <Bot size={16} strokeWidth={1.9} />
          <span className="hidden sm:inline">AI</span>
          <PanelRight size={13} className="hidden sm:block opacity-70" />
        </button>
      </div>

      {palette && (
        <div
          className="fixed inset-0 z-[60] grid items-start justify-items-center bg-black/50 p-4 pt-[12vh] backdrop-blur-sm"
          onClick={() => setPalette(false)}
          role="presentation"
        >
          <Command
            onClick={(event) => event.stopPropagation()}
            className="w-full max-w-2xl overflow-hidden rounded-2xl border border-line bg-panel shadow-raised"
          >
            <div className="flex items-center gap-3 border-b border-line p-4">
              <Search size={18} className="text-muted" />
              <Command.Input
                value={draft}
                onValueChange={setDraft}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && draft.trim()) {
                    event.preventDefault();
                    choose(draft.trim());
                  }
                  // cmdk keeps Escape to itself, so the palette is dismissed here
                  // rather than from the document-level shortcut listener.
                  if (event.key === "Escape") setPalette(false);
                }}
                autoFocus
                className="w-full bg-transparent text-[14px] text-fg outline-none placeholder:text-muted"
                placeholder="Что сделать в CRM?"
              />
              <button type="button" aria-label="Закрыть" onClick={() => setPalette(false)}>
                <X size={18} className="text-muted" />
              </button>
            </div>
            <Command.List className="max-h-80 overflow-auto p-2">
              <Command.Empty className="p-5 text-[13px] text-muted">
                Enter — передать команду AI.
              </Command.Empty>
              {EXAMPLES.map((example) => (
                <Command.Item
                  key={example}
                  onSelect={() => choose(example)}
                  className="cursor-pointer rounded-xl p-3 text-[13px] text-fg data-[selected=true]:bg-selected"
                >
                  {example}
                </Command.Item>
              ))}
            </Command.List>
            <p className="border-t border-line p-3 text-[11px] text-muted">
              Команда выполняется через backend AI flow с SSE и HITL.
            </p>
          </Command>
        </div>
      )}

      {sidebar && (
        <div className="fixed inset-0 z-[60] bg-black/40" onClick={() => setSidebar(false)} role="presentation">
          <aside
            onClick={(event) => event.stopPropagation()}
            className="absolute inset-y-0 right-0 w-full max-w-md border-l border-line bg-panel shadow-raised"
          >
            <button
              type="button"
              aria-label="Закрыть AI"
              onClick={() => setSidebar(false)}
              className="absolute right-3 top-3 z-10 rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
            >
              <X size={18} />
            </button>
            <AIAssistant key={draft} initialDraft={draft} className="h-full" />
          </aside>
        </div>
      )}
    </>
  );
}
