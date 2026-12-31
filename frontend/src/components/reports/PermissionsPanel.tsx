import { useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import * as panelApi from "../../api/accessPanel";
import { getEmailStatus } from "../../api/emailSettings";
import type { Panel, PanelEntry, PanelKind, Subject } from "../../api/accessPanel";
import { extractErrorMessage } from "../../api/client";
import { useToast } from "../../context/ToastContext";
import { useEscapeKey } from "../../hooks/useEscapeKey";
import * as filterApi from "../../api/dataFilter";
import type { DataFilter } from "../../api/dataFilter";
import { AccessContext } from "../../context/AccessContext";
import KebabMenu from "../KebabMenu";
import MenuIcon from "../MenuIcon";
import ScheduleEditor from "../ScheduleEditor";
import { Avatar } from "./Avatar";
import DataFilterSection from "./DataFilterSection";
import PermissionChecklist from "./PermissionChecklist";
import PermissionLevelsHelp from "./PermissionLevelsHelp";
import ReportScheduleSection from "./ReportScheduleSection";
import SubjectFilterEditor from "./SubjectFilterEditor";

const EMAIL = /^\S+@\S+\.\S+$/;
const CUSTOM = "__custom";

interface Undo {
  text: string;
  run: () => Promise<void>;
}

function originText(entry: PanelEntry): string {
  return entry.origins.length === 0 ? "Sem acesso direto" : entry.origins.map((o) => o.label).join(" · ");
}

/** "Gerenciar permissões" de um relatório ou de um modelo, no estilo do Power BI Service: quem tem acesso (pessoas e grupos,
 * com preset e origem), um campo só para adicionar (com autocompletar e convite por e-mail) e "Personalizar" para o detalhe
 * de cada item. Cada mudança grava na hora e dá para desfazer. Os dados são os mesmos de Gerenciar usuários. */
export default function PermissionsPanel({
  kind,
  itemId,
  itemName,
  onClose,
  onChanged,
  note,
  dataFilterDatasetId,
}: {
  kind: PanelKind;
  itemId: number;
  itemName: string;
  onClose: () => void;
  onChanged?: () => void;
  /** Aviso no topo da janela */
  note?: ReactNode;
  /** Modelo do item, só quando a pessoa pode configurar o filtro de dados dele */
  dataFilterDatasetId?: number | null;
}) {
  const { showToast } = useToast();
  const [panel, setPanel] = useState<Panel | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [suggestions, setSuggestions] = useState<Subject[]>([]);
  const [highlight, setHighlight] = useState(0);
  const [customOpen, setCustomOpen] = useState<string | null>(null);
  const [undo, setUndo] = useState<Undo | null>(null);
  const [busy, setBusy] = useState(false);
  const undoTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const access = useContext(AccessContext);
  // O que esta aberto embaixo de uma linha: o nivel de acesso, o filtro ou o horario
  const [open, setOpen] = useState<{ key: string; view: "access" | "filter" | "schedule" } | null>(null);
  const [filter, setFilter] = useState<DataFilter | null>(null);
  const [filterVersion, setFilterVersion] = useState(0);

  // Com os filtros abertos, a lateral vira o painel deles, como o painel Filtros do Power BI
  const filtering = open?.view === "filter" ? panel?.entries.find((e) => entryKey(e) === open.key) : undefined;
  useEscapeKey(() => (filtering ? setOpen(null) : onClose()), true);

  // Resumo do filtro de cada linha. Sem ele o painel funciona igual
  useEffect(() => {
    if (dataFilterDatasetId == null) return;
    let cancelled = false;
    Promise.resolve(filterApi.getDataFilter(dataFilterDatasetId))
      .then((next) => !cancelled && next && setFilter(next))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [dataFilterDatasetId]);

  function filterSummary(entry: PanelEntry): string | null {
    if (!filter?.enabled) return null;
    const rows = filter.values.filter((v) => (entry.subject_kind === "group" ? v.group_id : v.user_id) === entry.subject_id);
    const parts = filter.fields.flatMap((field) => {
      const own = rows.filter((v) => v.field_key === field.key);
      if (own.length === 0) return [];
      return [`${field.label}: ${own.some((v) => v.all_values) ? "todos" : own.map((v) => v.value).join(", ")}`];
    });
    const title = filter.active === false ? "Filtro (ainda não vale)" : "Filtro";
    return parts.length ? `${title}: ${parts.join(" · ")}` : `${title}: sem limite próprio`;
  }

  function menuItem(icon: string, label: string, run: () => void, close: () => void, danger = false) {
    return (
      <button
        type="button"
        className={`kebab-menu-item kebab-menu-item-with-icon${danger ? " kebab-menu-item-danger" : ""}`}
        onClick={() => {
          close();
          run();
        }}
      >
        <MenuIcon name={icon} />
        {label}
      </button>
    );
  }

  // "Avisar por e-mail": so no relatorio e com o servidor de e-mail configurado. Vem desmarcada
  const [emailReady, setEmailReady] = useState(false);
  const [notify, setNotify] = useState(false);
  useEffect(() => {
    if (kind !== "report") return;
    let cancelled = false;
    getEmailStatus()
      .then((status) => !cancelled && setEmailReady(status.configured))
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [kind]);

  function reportNotice(result: { notified?: boolean; notify_error?: string } | undefined) {
    if (result?.notified) showToast("Aviso enviado por e-mail.");
    else if (result?.notify_error) showToast(`Acesso dado, mas o e-mail não saiu: ${result.notify_error}`, "error");
  }

  const load = useCallback(async () => {
    try {
      setPanel(await panelApi.getPanel(kind, itemId));
      setLoadError(null);
    } catch (err) {
      setLoadError(extractErrorMessage(err) || "Não foi possível carregar as permissões.");
    }
  }, [kind, itemId]);

  useEffect(() => {
    void load();
    return () => {
      if (undoTimer.current) clearTimeout(undoTimer.current);
    };
  }, [load]);

  // Autocompletar: espera um instante depois da ultima tecla
  useEffect(() => {
    const text = query.trim();
    if (!text) {
      setSuggestions([]);
      return;
    }
    let cancelled = false;
    const id = setTimeout(() => {
      panelApi
        .searchSubjects(text)
        .then((list) => {
          if (!cancelled) {
            setSuggestions(list);
            setHighlight(0);
          }
        })
        .catch(() => {
          if (!cancelled) setSuggestions([]);
        });
    }, 220);
    return () => {
      cancelled = true;
      clearTimeout(id);
    };
  }, [query]);

  function offerUndo(next: Undo) {
    if (undoTimer.current) clearTimeout(undoTimer.current);
    setUndo(next);
    undoTimer.current = setTimeout(() => setUndo(null), 9000);
  }

  async function apply(entry: Pick<PanelEntry, "subject_kind" | "subject_id" | "name" | "permissions">, value: { preset?: string | null; permissions?: string[]; notify?: boolean }, text: string) {
    const previous = entry.permissions;
    setBusy(true);
    try {
      reportNotice(await panelApi.putSubject(kind, itemId, entry.subject_kind, entry.subject_id, value));
      await load();
      onChanged?.();
      offerUndo({
        text,
        run: async () => {
          await panelApi.putSubject(kind, itemId, entry.subject_kind, entry.subject_id, { permissions: previous });
          await load();
          onChanged?.();
        },
      });
    } catch (err) {
      showToast(extractErrorMessage(err) || "Não foi possível mudar o acesso.", "error");
    } finally {
      setBusy(false);
    }
  }

  async function addSubject(subject: Subject) {
    if (!panel) return;
    setQuery("");
    setSuggestions([]);
    const existing = panel.entries.find((e) => e.subject_kind === subject.kind && e.subject_id === subject.id);
    const first = panel.presets[0]?.key ?? "ver";
    await apply(
      existing ?? { subject_kind: subject.kind, subject_id: subject.id, name: subject.name, permissions: [] },
      { preset: first, ...(notify && !existing && subject.kind === "user" ? { notify: true } : {}) },
      `${subject.name} agora tem acesso.`,
    );
  }

  async function inviteEmail(email: string) {
    if (!panel) return;
    setQuery("");
    setSuggestions([]);
    setBusy(true);
    try {
      const result = await panelApi.inviteByEmail(kind, itemId, email, panel.presets[0]?.key ?? "ver", ...(notify ? [true] : []));
      await load();
      onChanged?.();
      if (result.notified || result.notify_error) reportNotice(result);
      else showToast(result.status === "applied" ? "Acesso dado." : "Convite criado. Avise a pessoa para se cadastrar com este e-mail.");
    } catch (err) {
      showToast(extractErrorMessage(err) || "Não foi possível convidar.", "error");
    } finally {
      setBusy(false);
    }
  }

  const trimmed = query.trim();
  // Contas do Power BI e servicos nao tem convite por e-mail: a pessoa precisa ja ter conta no portal
  const noInvite = kind === "connection" || kind === "service";
  const emailOption = !noInvite && EMAIL.test(trimmed) && !suggestions.some((s) => s.email?.toLowerCase() === trimmed.toLowerCase());
  const options: { key: string; label: string; sub?: string; subject?: Subject; email?: string }[] = [
    ...suggestions.map((s) => ({ key: `${s.kind}:${s.id}`, label: s.name, sub: s.kind === "group" ? "Grupo" : s.email ?? "", subject: s })),
    ...(emailOption ? [{ key: `email:${trimmed}`, label: `Convidar ${trimmed}`, sub: "Cria um convite com este acesso", email: trimmed }] : []),
  ];

  function chooseOption(option: (typeof options)[number]) {
    if (option.subject) void addSubject(option.subject);
    else if (option.email) void inviteEmail(option.email);
  }

  function onSelect(entry: PanelEntry, value: string) {
    if (value === CUSTOM) {
      setCustomOpen(customOpen === entryKey(entry) ? null : entryKey(entry));
      return;
    }
    if (value) void apply(entry, { preset: value }, `Acesso de ${entry.name} mudou.`);
  }

  const title = kind === "report" ? "relatório" : kind === "dataset" ? "modelo" : kind === "service" ? "serviço" : "conta";

  return (
    <>
      <div className="rpt-drawer-backdrop" onClick={onClose} aria-hidden="true" />
      <aside className="rpt-drawer" role="dialog" aria-modal="true" aria-label={`Gerenciar permissões ${kind === "connection" ? "da" : "do"} ${title} ${itemName}`}>
        <header>
          {filtering ? (
            <div className="pbf-title">
              <button type="button" className="btn btn-ghost btn-sm" aria-label="Voltar" onClick={() => setOpen(null)}>
                <span className="material-symbols-outlined" aria-hidden="true">arrow_back</span>
              </button>
              <div>
                <h2>Filtros</h2>
                <div className="rpt-sub">{filtering.name} · {itemName}</div>
              </div>
            </div>
          ) : (
            <div>
              <h2 style={{ display: "flex", alignItems: "center", gap: 8 }}>
                Gerenciar permissões
                <PermissionLevelsHelp kind={kind} />
              </h2>
              <div className="rpt-sub">{itemName}</div>
            </div>
          )}
          <button type="button" className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Fechar">
            <span className="material-symbols-outlined" aria-hidden="true">close</span>
          </button>
        </header>

        {filtering && dataFilterDatasetId != null && (
          <div className="rpt-drawer-body">
            <SubjectFilterEditor
              key={entryKey(filtering)}
              datasetId={dataFilterDatasetId}
              subject={{ kind: filtering.subject_kind, id: filtering.subject_id, name: filtering.name }}
              onSaved={(next) => {
                setFilter(next);
                setFilterVersion((v) => v + 1);
                onChanged?.();
              }}
            />
          </div>
        )}
        <div className="rpt-drawer-body" hidden={!!filtering}>
          {note}
          <div className="rpt-suggest">
            <input
              className="input"
              role="combobox"
              aria-expanded={options.length > 0}
              aria-label="Adicionar pessoas ou grupos"
              placeholder={noInvite ? "Adicionar pessoas ou grupos" : "Adicionar pessoas ou grupos (nome ou e-mail)"}
              value={query}
              disabled={busy || !panel}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  setHighlight((h) => Math.min(h + 1, options.length - 1));
                } else if (e.key === "ArrowUp") {
                  e.preventDefault();
                  setHighlight((h) => Math.max(h - 1, 0));
                } else if (e.key === "Enter" && options[highlight]) {
                  e.preventDefault();
                  chooseOption(options[highlight]);
                }
              }}
            />
            {emailReady && query.trim() && (
              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, margin: "8px 0", cursor: "pointer" }}>
                <input type="checkbox" checked={notify} onChange={(e) => setNotify(e.target.checked)} />
                Avisar por e-mail quem for adicionado (grupos não recebem)
              </label>
            )}
            {options.length > 0 && (
              <div className="rpt-suggest-list" role="listbox">
                {options.map((option, index) => (
                  <button key={option.key} type="button" role="option" aria-selected={index === highlight} onMouseDown={(e) => e.preventDefault()} onClick={() => chooseOption(option)}>
                    <Avatar name={option.label} picture={option.subject?.picture_url} group={option.subject?.kind === "group"} />
                    <span>
                      <div>{option.label}</div>
                      {option.sub && <div className="rpt-entry-origin">{option.sub}</div>}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>

          {undo && (
            <div className="rpt-undo" role="status">
              <span>{undo.text}</span>
              <button
                type="button"
                className="btn btn-ghost btn-sm"
                onClick={async () => {
                  const run = undo.run;
                  setUndo(null);
                  try {
                    await run();
                  } catch (err) {
                    showToast(extractErrorMessage(err) || "Não foi possível desfazer.", "error");
                  }
                }}
              >
                Desfazer
              </button>
            </div>
          )}

          {loadError && <p className="auth-error" role="alert">{loadError}</p>}
          {!panel && !loadError && (
            <div aria-hidden="true">
              <div className="rpt-skel" />
              <div className="rpt-skel" />
              <div className="rpt-skel" />
            </div>
          )}

          {panel && panel.entries.length === 0 && (
            <div className="rpt-empty" style={{ padding: "24px 8px" }}>
              <h3>Ninguém tem acesso ainda</h3>
              <p style={{ margin: 0 }}>Use o campo acima para adicionar uma pessoa, um grupo ou um e-mail.</p>
            </div>
          )}

          {panel && panel.entries.length > 0 && (
            <div role="list" aria-label="Quem tem acesso">
              {panel.entries.map((entry) => (
                <div key={entryKey(entry)} role="listitem">
                  <div className="rpt-entry rpt-entry-menu">
                    <Avatar name={entry.name} picture={entry.picture_url} group={entry.subject_kind === "group"} />
                    <div style={{ minWidth: 0 }}>
                      <div className="rpt-entry-name">{entry.name}</div>
                      <div className="rpt-entry-origin">{entry.email ? `${entry.email} · ` : entry.subject_kind === "group" ? "Grupo · " : ""}{originText(entry)}</div>
                      <div className="rpt-entry-origin">
                        Acesso: {panel.presets.find((p) => p.key === entry.preset)?.label ?? "Personalizado"}
                      </div>
                      {filterSummary(entry) && <div className="rpt-entry-origin">{filterSummary(entry)}</div>}
                    </div>
                    <div aria-label={`Opções de ${entry.name}`} role="group">
                      <KebabMenu floating>
                        {(close) => (
                          <>
                            {menuItem("edit", "Alterar acesso", () => setOpen({ key: entryKey(entry), view: "access" }), close)}
                            {dataFilterDatasetId != null && menuItem("filter_alt", "Filtro de dados", () => setOpen({ key: entryKey(entry), view: "filter" }), close)}
                            {kind === "report" && access?.can("membros.horario") &&
                              menuItem("schedule", "Horário de acesso", () => setOpen({ key: entryKey(entry), view: "schedule" }), close)}
                            {menuItem("delete", "Remover acesso", () => void apply(entry, { permissions: [] }, `Acesso de ${entry.name} removido.`), close, true)}
                          </>
                        )}
                      </KebabMenu>
                    </div>
                  </div>
                  {open?.key === entryKey(entry) && open.view !== "filter" && (
                    <div className="rpt-entry-inline">
                      {open.view === "access" ? (
                        <select
                          className="input"
                          aria-label={`Acesso de ${entry.name}`}
                          value={entry.preset && entry.preset !== "personalizado" ? entry.preset : "personalizado"}
                          disabled={busy}
                          onChange={(e) => onSelect(entry, e.target.value)}
                        >
                          {entry.preset === "personalizado" && <option value="personalizado" disabled>Personalizado</option>}
                          {panel.presets.map((preset) => (
                            <option key={preset.key} value={preset.key}>{preset.label}</option>
                          ))}
                          <option value={CUSTOM}>Personalizar…</option>
                        </select>
                      ) : (
                        <ScheduleEditor kind={entry.subject_kind} id={entry.subject_id} reportId={itemId} />
                      )}
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setOpen(null); setCustomOpen(null); }}>
                        Recolher
                      </button>
                    </div>
                  )}
                  {customOpen === entryKey(entry) && (
                    <PermissionChecklist
                      ariaLabel={`Itens de ${entry.name}`}
                      items={panel.permissions}
                      selected={entry.permissions}
                      busy={busy}
                      onChange={(next) => void apply(entry, { permissions: next }, `Acesso de ${entry.name} mudou.`)}
                    />
                  )}
                </div>
              ))}
            </div>
          )}

          {panel && kind === "report" && <ReportScheduleSection reportId={itemId} />}
          {panel && dataFilterDatasetId != null && filter?.enabled && (
            <DataFilterSection
              datasetId={dataFilterDatasetId}
              version={filterVersion}
              listed={panel.entries.map(entryKey)}
              onSaved={(next) => {
                setFilter(next);
                onChanged?.();
              }}
            />
          )}
        </div>
      </aside>
    </>
  );
}

function entryKey(entry: PanelEntry): string {
  return `${entry.subject_kind}:${entry.subject_id}`;
}
