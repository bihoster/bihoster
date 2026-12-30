import { useCallback, useEffect, useRef, useState, type CSSProperties, type FormEvent, type RefObject } from "react";
import { createPortal } from "react-dom";
import * as bookmarksApi from "../api/reportBookmarks";
import type { ReportBookmark } from "../api/reportBookmarks";
import { extractErrorMessage } from "../api/client";
import { useToast } from "../context/ToastContext";
import type { ReportEmbedHandle } from "./ReportEmbed";

const POPOVER_WIDTH = 340;
const MAX_NAME = 60;
// O Power BI pode nunca responder (relatorio travado ou ainda abrindo): a tela nao fica presa esperando
const CAPTURE_TIMEOUT_MS = 15_000;

const CAPTURE_ERROR = "Não foi possível capturar a visão atual. Espere o relatório terminar de carregar e tente de novo.";
const APPLY_ERROR = "Não foi possível aplicar o indicador. O relatório continua aberto.";

/** Botao "Indicadores" da barra do relatorio: as visoes que a propria pessoa salvou. Fica montado com o relatorio aberto,
 * porque tambem e ele que aplica o indicador padrao quando o relatorio termina de carregar. */
export default function ReportBookmarksMenu({
  embedRef,
  workspaceId,
  reportId,
  ready,
  onOpenChange,
}: {
  embedRef: RefObject<ReportEmbedHandle | null>;
  workspaceId: number;
  reportId: number;
  /** O relatorio terminou de desenhar */
  ready: boolean;
  /** Avisa a tela para o Esc fechar a lista, e nao o relatorio */
  onOpenChange?: (open: boolean) => void;
}) {
  const { showToast } = useToast();
  const [open, setOpen] = useState(false);
  const [position, setPosition] = useState<CSSProperties>({});
  const [items, setItems] = useState<ReportBookmark[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [asDefault, setAsDefault] = useState(false);
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  const [deleting, setDeleting] = useState<number | null>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  // O padrao so vale na abertura: depois que ele foi aplicado, ou que a pessoa escolheu um, nao entra mais sozinho
  const defaultHandledRef = useRef(false);
  const onOpenChangeRef = useRef(onOpenChange);
  onOpenChangeRef.current = onOpenChange;

  const load = useCallback(async () => {
    try {
      const list = await bookmarksApi.listBookmarks(workspaceId, reportId);
      setItems(list);
    } catch (err) {
      // O padrao so vale para a carga da abertura: uma leitura posterior nao troca o que a pessoa esta vendo
      defaultHandledRef.current = true;
      setError(extractErrorMessage(err) || "Não foi possível carregar os indicadores.");
    }
  }, [workspaceId, reportId]);

  useEffect(() => {
    void load();
  }, [load]);

  const apply = useCallback(
    async (item: ReportBookmark) => {
      try {
        const embed = embedRef.current;
        if (!embed) throw new Error("sem relatorio");
        await embed.applyBookmarkState(item.state);
        return true;
      } catch {
        showToast(APPLY_ERROR, "error");
        return false;
      }
    },
    [embedRef, showToast],
  );

  useEffect(() => {
    if (!ready || !items || defaultHandledRef.current) return;
    defaultHandledRef.current = true;
    const preferred = items.find((item) => item.is_default);
    if (preferred) void apply(preferred);
  }, [ready, items, apply]);

  useEffect(() => {
    onOpenChangeRef.current?.(open);
  }, [open]);

  const close = useCallback(() => {
    setOpen(false);
    setRenaming(null);
    setDeleting(null);
  }, []);

  function toggle() {
    if (open) return close();
    const rect = triggerRef.current?.getBoundingClientRect();
    if (rect) {
      const width = Math.min(POPOVER_WIDTH, window.innerWidth - 16);
      const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
      const top = rect.bottom + 8;
      setPosition({ top, left, width, maxHeight: `calc(100vh - ${top + 8}px)` });
    }
    setError(null);
    setOpen(true);
    // Lista que falhou na abertura do relatorio: tenta de novo agora
    if (!items) void load();
  }

  // Fecha com Esc ou clique fora
  useEffect(() => {
    if (!open) return;
    function handleKey(event: KeyboardEvent) {
      if (event.key !== "Escape") return;
      close();
      triggerRef.current?.focus();
    }
    function handleClick(event: MouseEvent) {
      const target = event.target as Node;
      if (panelRef.current?.contains(target) || triggerRef.current?.contains(target)) return;
      close();
    }
    document.addEventListener("keydown", handleKey);
    document.addEventListener("mousedown", handleClick);
    return () => {
      document.removeEventListener("keydown", handleKey);
      document.removeEventListener("mousedown", handleClick);
    };
  }, [open, close]);

  /** Grava e le a lista de novo (marcar um padrao muda o anterior) */
  async function save(action: () => Promise<unknown>, success: string) {
    setBusy(true);
    setError(null);
    try {
      await action();
      showToast(success);
      await load();
      return true;
    } catch (err) {
      setError(extractErrorMessage(err) || (err instanceof Error && err.message === CAPTURE_ERROR ? CAPTURE_ERROR : "Não foi possível salvar o indicador."));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function capture(): Promise<string> {
    let timer: ReturnType<typeof setTimeout> | undefined;
    const limit = new Promise<null>((resolve) => {
      timer = setTimeout(() => resolve(null), CAPTURE_TIMEOUT_MS);
    });
    const state = await Promise.race([embedRef.current?.captureBookmarkState() ?? Promise.resolve(null), limit]);
    clearTimeout(timer);
    if (!state) throw new Error(CAPTURE_ERROR);
    return state;
  }

  async function handleCreate(event: FormEvent) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed || busy) return;
    const saved = await save(
      async () => bookmarksApi.createBookmark(workspaceId, reportId, { name: trimmed, state: await capture(), is_default: asDefault }),
      "Indicador salvo.",
    );
    if (saved) {
      // Salvar a visao atual nao deve disparar o padrao por cima dela
      defaultHandledRef.current = true;
      setName("");
      setAsDefault(false);
    }
  }

  async function handleRename(event: FormEvent) {
    event.preventDefault();
    if (!renaming || busy) return;
    const trimmed = renaming.name.trim();
    if (!trimmed) return;
    const saved = await save(() => bookmarksApi.updateBookmark(workspaceId, reportId, renaming.id, { name: trimmed }), "Indicador renomeado.");
    if (saved) setRenaming(null);
  }

  async function handleApply(item: ReportBookmark) {
    defaultHandledRef.current = true;
    if (await apply(item)) close();
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        className="fullscreen-action"
        onClick={toggle}
        title="Indicadores: visões do relatório salvas por você"
        aria-haspopup="dialog"
        aria-expanded={open}
      >
        <span className="material-symbols-outlined" aria-hidden="true">
          bookmark
        </span>
        <span>Indicadores</span>
      </button>
      {open &&
        createPortal(
          <div ref={panelRef} className="bookmarks-menu" role="dialog" aria-label="Indicadores" style={position}>
            <h2 className="bookmarks-title">Indicadores</h2>
            <p className="bookmarks-note">Guardam os filtros, as segmentações e a página. Só você vê os seus.</p>
            {error && (
              <p className="bookmarks-error" role="alert">
                {error}
              </p>
            )}
            {!items ? (
              !error && <p className="bookmarks-note">Carregando...</p>
            ) : items.length === 0 ? (
              <p className="bookmarks-note">Nenhum indicador salvo neste relatório.</p>
            ) : (
              <ul className="bookmarks-list">
                {items.map((item) => (
                  <li key={item.id} className="bookmarks-item">
                    {renaming?.id === item.id ? (
                      <form className="bookmarks-inline" onSubmit={handleRename}>
                        <input
                          aria-label="Novo nome do indicador"
                          value={renaming.name}
                          maxLength={MAX_NAME}
                          autoFocus
                          onChange={(e) => setRenaming({ id: item.id, name: e.target.value })}
                        />
                        <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !renaming.name.trim()}>
                          Salvar
                        </button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setRenaming(null)}>
                          Cancelar
                        </button>
                      </form>
                    ) : deleting === item.id ? (
                      <div className="bookmarks-inline">
                        <span className="bookmarks-question">Excluir "{item.name}"?</span>
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          disabled={busy}
                          onClick={async () => {
                            if (await save(() => bookmarksApi.deleteBookmark(workspaceId, reportId, item.id), "Indicador excluído.")) setDeleting(null);
                          }}
                        >
                          Excluir
                        </button>
                        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setDeleting(null)}>
                          Cancelar
                        </button>
                      </div>
                    ) : (
                      <>
                        <button type="button" className="bookmarks-apply" onClick={() => void handleApply(item)} title={`Aplicar "${item.name}"`}>
                          <span className="bookmarks-name">{item.name}</span>
                          {item.is_default && <span className="bookmarks-badge">Padrão</span>}
                        </button>
                        <div className="bookmarks-actions">
                          <IconButton
                            icon="sync"
                            label={`Atualizar "${item.name}" com a visão atual`}
                            disabled={busy}
                            onClick={() =>
                              void save(
                                async () => bookmarksApi.updateBookmark(workspaceId, reportId, item.id, { state: await capture() }),
                                "Indicador atualizado.",
                              )
                            }
                          />
                          <IconButton
                            icon="edit"
                            label={`Renomear "${item.name}"`}
                            disabled={busy}
                            onClick={() => {
                              setDeleting(null);
                              setRenaming({ id: item.id, name: item.name });
                            }}
                          />
                          <IconButton
                            icon={item.is_default ? "keep_off" : "keep"}
                            label={item.is_default ? `Deixar de usar "${item.name}" como padrão` : `Usar "${item.name}" como padrão`}
                            disabled={busy}
                            onClick={() => {
                              // A escolha vale para a proxima abertura: nao mexe no que esta na tela
                              defaultHandledRef.current = true;
                              void save(
                                () => bookmarksApi.updateBookmark(workspaceId, reportId, item.id, { is_default: !item.is_default }),
                                item.is_default ? "O relatório volta a abrir sem indicador." : "Indicador padrão definido.",
                              );
                            }}
                          />
                          <IconButton
                            icon="delete"
                            label={`Excluir "${item.name}"`}
                            disabled={busy}
                            onClick={() => {
                              setRenaming(null);
                              setDeleting(item.id);
                            }}
                          />
                        </div>
                      </>
                    )}
                  </li>
                ))}
              </ul>
            )}
            <form className="bookmarks-new" onSubmit={handleCreate}>
              <label htmlFor="bookmark-name">Salvar a visão atual</label>
              <input id="bookmark-name" placeholder="Nome do indicador" value={name} maxLength={MAX_NAME} onChange={(e) => setName(e.target.value)} />
              <label className="bookmarks-check">
                <input type="checkbox" checked={asDefault} onChange={(e) => setAsDefault(e.target.checked)} />
                Usar como padrão
              </label>
              <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !name.trim()}>
                Salvar
              </button>
            </form>
          </div>,
          document.body,
        )}
    </>
  );
}

function IconButton({ icon, label, disabled, onClick }: { icon: string; label: string; disabled: boolean; onClick: () => void }) {
  return (
    <button type="button" className="bookmarks-icon" title={label} aria-label={label} disabled={disabled} onClick={onClick}>
      <span className="material-symbols-outlined" aria-hidden="true">
        {icon}
      </span>
    </button>
  );
}
