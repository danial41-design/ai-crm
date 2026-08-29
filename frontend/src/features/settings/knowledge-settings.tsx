"use client";

import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileText,
  Image as ImageIcon,
  Loader2,
  Music,
  Pencil,
  RefreshCw,
  Sheet,
  Trash2,
  Upload,
  Video,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Panel } from "@/components/ui/panel";
import { api, apiDownload, apiUpload } from "@/lib/api";
import type { KnowledgeAsset, KnowledgeMeta, KnowledgeUploadResult } from "@/lib/contracts";

/** Extraction runs in the worker, so the list has to ask whether it has finished. */
const POLL_MS = 4000;

const FIELD =
  "w-full rounded-xl border border-line bg-subtle px-3 py-2 text-[13px] text-fg outline-none placeholder:text-muted focus:border-line-strong";

const STATUS_LABEL: Record<string, string> = {
  PROCESSING: "Обрабатывается",
  READY: "Готов",
  FAILED: "Ошибка",
};

const STATUS_TONE: Record<string, string> = {
  PROCESSING: "border-warn-border bg-warn-soft text-warn",
  READY: "border-accent-border bg-accent-soft text-accent",
  FAILED: "border-danger-border bg-danger-soft text-danger",
};

const KIND_ICON: Record<string, typeof FileText> = {
  document: FileText,
  text: FileText,
  spreadsheet: Sheet,
  image: ImageIcon,
  audio: Music,
  video: Video,
};

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} Б`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} КБ`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
}

function UploadForm({
  meta,
  onUploaded,
}: {
  meta: KnowledgeMeta | null;
  onUploaded: (results: KnowledgeUploadResult[]) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [tags, setTags] = useState<string[]>([]);
  const formRef = useRef<HTMLFormElement>(null);

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    if (!(data.get("files") as File | null)?.size) {
      setError("Выберите хотя бы один файл.");
      return;
    }
    data.set("tags", tags.join(","));
    setBusy(true);
    setError("");
    try {
      onUploaded(await apiUpload<KnowledgeUploadResult[]>("/knowledge", data));
      form.reset();
      setTags([]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Загрузить не удалось.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Panel className="p-5">
      <h2 className="text-[15px] font-bold text-heading">Загрузить материалы</h2>
      <p className="mt-1 text-[12px] leading-relaxed text-muted">
        ИИ читает текст из этих файлов, чтобы отвечать клиентам фактами, а не догадками.
        Отправлять файл клиенту он сможет только после того, как вы это разрешите.
      </p>

      <form ref={formRef} onSubmit={submit} className="mt-4 space-y-3">
        <label className="block">
          <span className="mb-1.5 block text-[12px] font-semibold text-muted">
            Файлы (можно несколько)
          </span>
          <input
            type="file"
            name="files"
            multiple
            required
            accept={meta?.accept}
            aria-label="Файлы"
            className="w-full rounded-xl border border-dashed border-line bg-subtle px-3 py-3 text-[12px] text-muted file:mr-3 file:rounded-lg file:border-0 file:bg-solid file:px-3 file:py-1.5 file:text-[12px] file:font-semibold file:text-solid-fg"
          />
        </label>

        <div className="grid gap-3 sm:grid-cols-2">
          <label className="block">
            <span className="mb-1.5 block text-[12px] font-semibold text-muted">
              Название (для одного файла)
            </span>
            <input name="title" placeholder="Прайс-лист 2026" className={FIELD} />
          </label>
          <label className="flex items-center gap-2 self-end pb-2">
            <input
              type="checkbox"
              name="sendable"
              value="true"
              className="h-4 w-4 rounded border-line accent-[var(--accent)]"
            />
            <span className="text-[12px] font-semibold text-fg">
              ИИ может отправлять клиентам
            </span>
          </label>
        </div>

        <label className="block">
          <span className="mb-1.5 block text-[12px] font-semibold text-muted">Описание</span>
          <textarea
            name="description"
            rows={2}
            maxLength={4000}
            placeholder="Когда этот материал полезен клиенту"
            className={`${FIELD} resize-y`}
          />
        </label>

        <div>
          <span className="mb-1.5 block text-[12px] font-semibold text-muted">Теги</span>
          <div className="flex flex-wrap gap-1.5">
            {(meta?.suggested_tags ?? []).map((tag) => {
              const active = tags.includes(tag);
              return (
                <button
                  key={tag}
                  type="button"
                  aria-pressed={active}
                  onClick={() =>
                    setTags((current) =>
                      current.includes(tag)
                        ? current.filter((item) => item !== tag)
                        : [...current, tag],
                    )
                  }
                  className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    active
                      ? "border-accent-border bg-accent-soft text-accent"
                      : "border-line text-muted hover:bg-hovered"
                  }`}
                >
                  {tag}
                </button>
              );
            })}
          </div>
        </div>

        {error && (
          <p className="rounded-xl border border-danger-border bg-danger-soft p-2.5 text-[12px] text-danger">
            {error}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-3">
          <button
            disabled={busy}
            className="inline-flex items-center gap-2 rounded-xl bg-solid px-4 py-2 text-[13px] font-bold text-solid-fg transition-colors hover:bg-solid-hover disabled:opacity-60"
          >
            {busy ? <Loader2 className="animate-spin" size={15} /> : <Upload size={15} />}
            Загрузить
          </button>
          {meta && (
            <span className="text-[11px] text-muted">
              {meta.extensions.join(" · ")} · до {Math.max(...Object.values(meta.limits_mb))} МБ
            </span>
          )}
        </div>
      </form>
    </Panel>
  );
}

function EditForm({
  asset,
  meta,
  onSaved,
  onCancel,
}: {
  asset: KnowledgeAsset;
  meta: KnowledgeMeta | null;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const [tags, setTags] = useState<string[]>(asset.tags);
  const [sendable, setSendable] = useState(asset.sendable);
  const [autoAttachFirstContact, setAutoAttachFirstContact] = useState(
    asset.auto_attach_first_contact,
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  // Suggested tags plus whatever this material already carries, so a custom tag added
  // elsewhere stays visible and removable rather than silently disappearing on save.
  const options = [...new Set([...(meta?.suggested_tags ?? []), ...asset.tags])];

  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = new FormData(event.currentTarget);
    setBusy(true);
    setError("");
    try {
      await api(`/knowledge/${asset.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          title: String(form.get("title") ?? "").trim() || asset.title,
          description: String(form.get("description") ?? "").trim() || null,
          send_conditions: String(form.get("send_conditions") ?? "").trim() || null,
          tags,
          sendable,
          auto_attach_first_contact: autoAttachFirstContact,
          expected_version: asset.version,
        }),
      });
      onSaved();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Сохранить не удалось.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="mt-3 space-y-3 border-t border-line pt-3">
      <label className="block">
        <span className="mb-1.5 block text-[11px] font-semibold text-muted">Название</span>
        <input name="title" defaultValue={asset.title} className={FIELD} />
      </label>
      <label className="block">
        <span className="mb-1.5 block text-[11px] font-semibold text-muted">Описание</span>
        <textarea
          name="description"
          rows={2}
          maxLength={4000}
          defaultValue={asset.description ?? ""}
          className={`${FIELD} resize-y`}
        />
      </label>

      <div>
        <span className="mb-1.5 block text-[11px] font-semibold text-muted">Теги</span>
        <div className="flex flex-wrap gap-1.5">
          {options.map((tag) => {
            const active = tags.includes(tag);
            return (
              <button
                key={tag}
                type="button"
                aria-pressed={active}
                onClick={() =>
                  setTags((current) =>
                    current.includes(tag)
                      ? current.filter((item) => item !== tag)
                      : [...current, tag],
                  )
                }
                className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                  active
                    ? "border-accent-border bg-accent-soft text-accent"
                    : "border-line text-muted hover:bg-hovered"
                }`}
              >
                {tag}
              </button>
            );
          })}
        </div>
      </div>

      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={sendable}
          onChange={(event) => setSendable(event.target.checked)}
          className="h-4 w-4 rounded border-line accent-[var(--accent)]"
        />
        <span className="text-[12px] font-semibold text-fg">ИИ может отправлять клиентам</span>
      </label>

      {sendable && (
        <>
          <label className="block">
            <span className="mb-1.5 block text-[11px] font-semibold text-muted">
              Условия отправки
            </span>
            <input
              name="send_conditions"
              defaultValue={asset.send_conditions ?? ""}
              maxLength={1000}
              placeholder="Например: только когда клиент просит прайс"
              className={FIELD}
            />
          </label>

          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={autoAttachFirstContact}
              onChange={(event) => setAutoAttachFirstContact(event.target.checked)}
              className="h-4 w-4 rounded border-line accent-[var(--accent)]"
            />
            <span className="text-[12px] font-semibold text-fg">
              Прикреплять к первому автосообщению
            </span>
          </label>
          {autoAttachFirstContact && (
            <p className="pl-6 text-[11px] text-muted">
              Автопилот сам приложит этот файл к самому первому сообщению новому лиду
              (не к напоминаниям и не к обычным ответам).
            </p>
          )}
        </>
      )}

      {error && (
        <p className="rounded-xl border border-danger-border bg-danger-soft p-2.5 text-[12px] text-danger">
          {error}
        </p>
      )}

      <div className="flex gap-2">
        <button
          disabled={busy}
          className="inline-flex items-center gap-2 rounded-xl bg-solid px-3.5 py-1.5 text-[12px] font-bold text-solid-fg hover:bg-solid-hover disabled:opacity-60"
        >
          {busy && <Loader2 className="animate-spin" size={13} />}
          Сохранить
        </button>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-xl border border-line px-3.5 py-1.5 text-[12px] font-semibold text-muted hover:bg-hovered"
        >
          Отмена
        </button>
      </div>
    </form>
  );
}

function AssetRow({
  asset,
  meta,
  onChanged,
}: {
  asset: KnowledgeAsset;
  meta: KnowledgeMeta | null;
  onChanged: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const Icon = KIND_ICON[asset.kind] ?? FileText;

  async function act(action: () => Promise<unknown>, failure: string) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
      onChanged();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : failure);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="border-b border-line p-4 last:border-0">
      <div className="flex items-start gap-3">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-subtle text-muted">
          <Icon size={16} />
        </span>

        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <b className="text-[13px] font-semibold text-heading">{asset.title}</b>
            <span
              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                STATUS_TONE[asset.status]
              }`}
            >
              {STATUS_LABEL[asset.status] ?? asset.status}
            </span>
            {asset.sendable && (
              <span className="inline-flex items-center gap-1 rounded-full border border-accent-border bg-accent-soft px-2 py-0.5 text-[10px] font-semibold text-accent">
                <CheckCircle2 size={10} />
                Можно отправлять
              </span>
            )}
            {asset.auto_attach_first_contact && (
              <span className="inline-flex items-center gap-1 rounded-full border border-line bg-subtle px-2 py-0.5 text-[10px] font-semibold text-muted">
                Прикрепляется к первому сообщению
              </span>
            )}
          </div>

          <p className="mt-1 truncate text-[11px] text-muted">
            {asset.file_name} · {size(asset.byte_size)}
            {asset.status === "READY" && ` · ${asset.chunk_count} фрагм.`}
            {asset.uploaded_by && ` · ${asset.uploaded_by}`} ·{" "}
            {new Date(asset.uploaded_at).toLocaleDateString("ru-RU")}
          </p>

          {asset.description && (
            <p className="mt-1.5 text-[12px] leading-relaxed text-fg">{asset.description}</p>
          )}

          {asset.tags.length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1">
              {asset.tags.map((tag) => (
                <span
                  key={tag}
                  className="rounded-full bg-subtle px-2 py-0.5 text-[10px] text-muted"
                >
                  {tag}
                </span>
              ))}
            </div>
          )}

          {asset.error && (
            <p
              className={`mt-2 flex items-start gap-1.5 text-[11px] ${
                asset.status === "FAILED" ? "text-danger" : "text-muted"
              }`}
            >
              <AlertTriangle size={12} className="mt-0.5 shrink-0" />
              {asset.error}
            </p>
          )}

          {asset.status === "READY" && asset.text_length === 0 && !asset.error && (
            <p className="mt-2 text-[11px] text-muted">
              Текст не извлечён — ИИ найдёт материал только по названию, описанию и тегам.
            </p>
          )}

          {error && <p className="mt-2 text-[11px] text-danger">{error}</p>}

          {editing && (
            <EditForm
              asset={asset}
              meta={meta}
              onSaved={() => {
                setEditing(false);
                onChanged();
              }}
              onCancel={() => setEditing(false)}
            />
          )}
        </div>

        <div className="flex shrink-0 gap-1">
          <button
            type="button"
            aria-label={`Скачать ${asset.title}`}
            disabled={busy}
            onClick={() =>
              void act(
                () => apiDownload(`/knowledge/${asset.id}/file`, asset.file_name),
                "Скачать не удалось.",
              )
            }
            className="rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg disabled:opacity-50"
          >
            <Download size={15} />
          </button>
          {asset.status === "FAILED" && (
            <button
              type="button"
              aria-label={`Обработать заново ${asset.title}`}
              disabled={busy}
              onClick={() =>
                void act(
                  () => api(`/knowledge/${asset.id}/reprocess`, { method: "POST" }),
                  "Повторить обработку не удалось.",
                )
              }
              className="rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg disabled:opacity-50"
            >
              <RefreshCw size={15} />
            </button>
          )}
          <button
            type="button"
            aria-label={`Изменить ${asset.title}`}
            onClick={() => setEditing((open) => !open)}
            className="rounded-lg p-2 text-muted hover:bg-hovered hover:text-fg"
          >
            <Pencil size={15} />
          </button>
          <button
            type="button"
            aria-label={`Удалить ${asset.title}`}
            disabled={busy}
            onClick={() => {
              // Deleting removes the original as well as the row, so it is not undoable.
              if (!window.confirm(`Удалить «${asset.title}»? Файл будет удалён безвозвратно.`)) {
                return;
              }
              void act(
                () => api(`/knowledge/${asset.id}`, { method: "DELETE" }),
                "Удалить не удалось.",
              );
            }}
            className="rounded-lg p-2 text-muted hover:bg-hovered hover:text-danger disabled:opacity-50"
          >
            <Trash2 size={15} />
          </button>
        </div>
      </div>
    </li>
  );
}

export function KnowledgeSettings() {
  const [assets, setAssets] = useState<KnowledgeAsset[]>([]);
  const [meta, setMeta] = useState<KnowledgeMeta | null>(null);
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState<KnowledgeUploadResult[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setAssets(await api<KnowledgeAsset[]>("/knowledge"));
  }, []);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const [list, description] = await Promise.all([
          api<KnowledgeAsset[]>("/knowledge"),
          api<KnowledgeMeta>("/knowledge/meta"),
        ]);
        if (cancelled) return;
        setAssets(list);
        setMeta(description);
      } catch (reason) {
        if (!cancelled) {
          setError(reason instanceof Error ? reason.message : "База знаний недоступна.");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // Extraction happens in the worker, so a material in PROCESSING is the only reason to
  // keep polling; once everything has settled the panel goes quiet.
  const pending = assets.some((asset) => asset.status === "PROCESSING");
  useEffect(() => {
    if (!pending) return;
    const timer = setInterval(() => void load().catch(() => undefined), POLL_MS);
    return () => clearInterval(timer);
  }, [pending, load]);

  const needle = search.trim().toLowerCase();
  const visible = needle
    ? assets.filter((asset) =>
        [asset.title, asset.description ?? "", asset.file_name, ...asset.tags]
          .join(" ")
          .toLowerCase()
          .includes(needle),
      )
    : assets;

  return (
    <div className="space-y-4">
      <UploadForm
        meta={meta}
        onUploaded={(results) => {
          setNotice(results);
          void load().catch(() => undefined);
        }}
      />

      {notice.length > 0 && (
        <Panel className="p-4">
          <ul className="space-y-1.5">
            {notice.map((result) => (
              <li
                key={result.file_name}
                className={`flex items-start gap-2 text-[12px] ${
                  result.status === "accepted" ? "text-muted" : "text-danger"
                }`}
              >
                {result.status === "accepted" ? (
                  <CheckCircle2 size={13} className="mt-0.5 shrink-0" />
                ) : (
                  <AlertTriangle size={13} className="mt-0.5 shrink-0" />
                )}
                <span>
                  <b className="text-heading">{result.file_name}</b>{" "}
                  {result.status === "accepted" ? "принят, идёт обработка." : result.error}
                </span>
              </li>
            ))}
          </ul>
          <button
            type="button"
            onClick={() => setNotice([])}
            className="mt-3 text-[11px] font-semibold text-muted hover:text-fg"
          >
            Скрыть
          </button>
        </Panel>
      )}

      <Panel>
        <div className="flex flex-wrap items-center gap-3 border-b border-line p-4">
          <h2 className="text-[15px] font-bold text-heading">
            Материалы
            {assets.length > 0 && (
              <span className="ml-2 text-[12px] font-semibold text-muted">{assets.length}</span>
            )}
          </h2>
          <input
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Поиск по названию, описанию или тегу"
            aria-label="Поиск материалов"
            className={`${FIELD} ml-auto max-w-xs`}
          />
        </div>

        {error && (
          <p className="m-4 rounded-xl border border-danger-border bg-danger-soft p-3 text-[12px] text-danger">
            {error}
          </p>
        )}

        {loading ? (
          <p className="flex items-center justify-center gap-2 p-10 text-[12px] text-muted">
            <Loader2 className="animate-spin" size={15} />
            Загружаем…
          </p>
        ) : visible.length === 0 ? (
          <div className="px-6 py-14 text-center">
            <FileText size={24} className="mx-auto text-muted" />
            <b className="mt-3 block text-[14px] text-heading">
              {assets.length === 0 ? "Материалов пока нет" : "Ничего не найдено"}
            </b>
            <p className="mx-auto mt-2 max-w-sm text-[12px] leading-relaxed text-muted">
              {assets.length === 0
                ? "Загрузите прайс, презентацию или инструкцию — ИИ будет отвечать клиентам по ним, а не по догадкам."
                : "Измените запрос."}
            </p>
          </div>
        ) : (
          <ul>
            {visible.map((asset) => (
              <AssetRow
                key={asset.id}
                asset={asset}
                meta={meta}
                onChanged={() => void load().catch(() => undefined)}
              />
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}
