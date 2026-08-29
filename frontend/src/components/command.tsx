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

/** Cmd/Ctrl+K palette plus the AI sidebar it hands the command over to. */
export function AICommand() {
  const [palette, setPalette] = useState(false);
  const [sidebar, setSidebar] = useState(false);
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
  }, [palette]);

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
          className="hidden items-center gap-2 rounded-[10px] border border-line bg-subtle px-3 py-[7px] text-[12px] text-muted transition-colors hover:border-line-strong hover:text-fg sm:flex"
        >
          <Search size={15} />
          Команда
          <kbd className="text-[11px] text-muted">Ctrl K</kbd>
        </button>
        <button
          type="button"
          onClick={() => setSidebar(true)}
          className="flex items-center gap-2 rounded-[10px] bg-solid px-3 py-[7px] text-[12px] font-bold text-solid-fg transition-colors hover:bg-solid-hover"
        >
          <Bot size={16} />
          <span className="hidden sm:inline">AI</span>
          <PanelRight size={14} />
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
