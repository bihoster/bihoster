import { useEffect, useRef, useState } from "react";
import { extractErrorMessage } from "../../api/client";
import * as filterApi from "../../api/dataFilter";
import type { DataFilter, FilterColumn, FilterField, FilterValueInput } from "../../api/dataFilter";
import { useToast } from "../../context/ToastContext";
import { copyText } from "../../utils/clipboard";
import { keyFromLabel } from "../../utils/filterKey";
import PendingFilter from "./PendingFilter";

export interface FilterSubject {
  kind: "user" | "group";
  id: number;
  name: string;
}

const DEFAULT_ROLE = "Filtro do portal";
const MAX_FIELDS = 10;

interface Card {
  field: FilterField;
  /** Coluna que ainda não faz parte do filtro gravado */
  isNew: boolean;
  onPage: boolean;
  selected: string[];
  all: boolean;
  options: string[] | null;
  truncated: boolean;
  message: string | null;
  search: string;
  typed: string;
}

const mine = (row: { group_id: number | null; user_id: number | null }, subject: FilterSubject) =>
  subject.kind === "group" ? row.group_id === subject.id : row.user_id === subject.id;

const columnKey = (table?: string | null, column?: string | null) => JSON.stringify([table, column]);

function newField(table: string, column: string, taken: FilterField[]): FilterField {
  const base = keyFromLabel(column) || "campo";
  let key = base;
  for (let n = 2; taken.some((f) => f.key === key); n += 1) key = `${base.slice(0, 36)}_${n}`;
  const label = taken.some((f) => f.label === column) ? `${column} (${table})` : column;
  return { key, label: label.slice(0, 80), table, column };
}

const blank = { selected: [], all: false, options: null, truncated: false, message: null, search: "", typed: "" };

/** Um cartão para cada filtro já gravado e para cada coluna do relatório que ainda pode virar filtro. */
function buildCards(filter: DataFilter, columns: FilterColumn[], subject: FilterSubject): Card[] {
  const cards: Card[] = filter.fields.map(({ key, label, table, column }) => {
    const own = filter.values.filter((v) => mine(v, subject) && v.field_key === key);
    return {
      ...blank,
      field: { key, label, table, column },
      isNew: false,
      onPage: true,
      selected: own.filter((v) => !v.all_values && v.value != null).map((v) => v.value as string),
      all: own.some((v) => v.all_values),
    };
  });
  const used = new Set(cards.map((c) => columnKey(c.field.table, c.field.column)));
  const slicers = columns.some((c) => (c.slicer_pages?.length ?? 0) > 0);
  for (const column of columns) {
    if (used.has(columnKey(column.table, column.column))) continue;
    const field = newField(column.table, column.column, cards.map((c) => c.field));
    cards.push({ ...blank, field, isNew: true, onPage: !slicers || (column.slicer_pages?.length ?? 0) > 0 });
  }
  return cards;
}

function summary(card: Card): string {
  if (card.all) return "é (Tudo selecionado)";
  if (card.selected.length === 0) return "é (Tudo)";
  if (card.selected.length <= 3) return `é ${card.selected.join(" ou ")}`;
  return `é ${card.selected.length} selecionados`;
}

const touched = (card: Card) => card.all || card.selected.length > 0;

/** Os filtros de um grupo ou de uma pessoa, no formato do painel Filtros do Power BI: um cartão por filtro, marcar já aplica. */
export default function SubjectFilterEditor({
  datasetId,
  subject,
  onSaved,
}: {
  datasetId: number;
  subject: FilterSubject;
  onSaved: (next: DataFilter) => void;
}) {
  const { showToast } = useToast();
  const [filter, setFilter] = useState<DataFilter | null>(null);
  const [cards, setCards] = useState<Card[] | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [showAll, setShowAll] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [status, setStatus] = useState<"" | "saving" | "saved">("");
  const [error, setError] = useState<string | null>(null);
  // Ligar o filtro (ou criar um filtro novo) mexe com todo mundo: pede um sim antes da primeira gravação
  const [confirming, setConfirming] = useState<Card[] | null>(null);
  const [published, setPublished] = useState(false);
  // O que está valendo agora, para as gravações em fila não usarem um estado velho
  const latest = useRef<{ filter: DataFilter | null; cards: Card[] }>({ filter: null, cards: [] });
  const queue = useRef<Promise<void>>(Promise.resolve());

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      filterApi.getDataFilter(datasetId),
      filterApi.listColumns(datasetId).catch((err) => ({
        columns: [] as FilterColumn[],
        message: extractErrorMessage(err) || "Não foi possível listar os filtros do relatório.",
        slicers_read: false,
      })),
    ])
      .then(([current, list]) => {
        if (cancelled) return;
        const next = buildCards(current, list.columns, subject);
        latest.current = { filter: current, cards: next };
        setFilter(current);
        setCards(next);
        setNotice(list.slicers_read === false ? "Não deu para ler as páginas do relatório: aparecem as colunas do modelo." : list.message);
      })
      .catch((err) => !cancelled && setError(extractErrorMessage(err) || "Não foi possível ler o filtro de dados."));
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId, subject.kind, subject.id]);

  function update(next: Card[]) {
    latest.current = { ...latest.current, cards: next };
    setCards(next);
  }

  function patch(key: string, change: Partial<Card>) {
    update(latest.current.cards.map((card) => (card.field.key === key ? { ...card, ...change } : card)));
  }

  async function write() {
    const current = latest.current.filter;
    if (!current) return;
    const kept = latest.current.cards.filter((card) => !card.isNew || touched(card));
    if (!current.enabled && !kept.some(touched)) return;
    if (kept.length > MAX_FIELDS) {
      setError(`No máximo ${MAX_FIELDS} filtros por modelo.`);
      return;
    }
    setStatus("saving");
    setError(null);
    const base = filterApi.toInput(current);
    const who = { group_id: subject.kind === "group" ? subject.id : null, user_id: subject.kind === "user" ? subject.id : null };
    const own = kept.flatMap((card): FilterValueInput[] => {
      if (card.all) return [{ ...who, field_key: card.field.key, value: null, all_values: true }];
      return card.selected.map((value) => ({ ...who, field_key: card.field.key, value, all_values: false }));
    });
    try {
      const next = await filterApi.saveDataFilter(datasetId, {
        role_name: base.role_name || DEFAULT_ROLE,
        fields: [...base.fields, ...kept.filter((card) => card.isNew).map((card) => card.field)],
        values: [...base.values.filter((v) => !mine(v, subject)), ...own],
      });
      const saved = new Set(next.fields.map((f) => f.key));
      latest.current = { ...latest.current, filter: next };
      setFilter(next);
      update(latest.current.cards.map((card) => (saved.has(card.field.key) ? { ...card, isNew: false } : card)));
      if (!current.enabled || kept.some((card) => card.isNew)) setPublished(true);
      setStatus("saved");
      onSaved(next);
    } catch (err) {
      setStatus("");
      setError(extractErrorMessage(err) || "Não foi possível aplicar o filtro.");
    }
  }

  const save = () => {
    queue.current = queue.current.then(write);
  };

  function change(key: string, next: Partial<Card>) {
    const before = latest.current.cards;
    patch(key, next);
    const card = latest.current.cards.find((c) => c.field.key === key);
    if (!card) return;
    const current = latest.current.filter;
    if (touched(card) && (!current?.enabled || card.isNew)) setConfirming((pending) => pending ?? before);
    else if (!confirming) save();
  }

  async function loadValues(card: Card, input: { reload?: boolean; add?: string } = {}) {
    const { key, table, column } = card.field;
    if (!table || !column) {
      patch(key, { options: card.selected });
      return;
    }
    try {
      const result = await filterApi.columnValues(datasetId, { table, column, ...input });
      const now = latest.current.cards.find((c) => c.field.key === key);
      if (!now) return;
      const options = [...result.values, ...now.selected.filter((v) => !result.values.includes(v))];
      patch(key, { options, truncated: result.truncated, message: result.message });
      const added = input.add?.trim();
      if (added) change(key, { typed: "", all: false, selected: now.selected.includes(added) ? now.selected : [...now.selected, added] });
    } catch (err) {
      patch(key, { options: latest.current.cards.find((c) => c.field.key === key)?.selected ?? [], message: extractErrorMessage(err) || "Não foi possível ler os valores." });
    }
  }

  function toggle(card: Card) {
    const opening = open !== card.field.key;
    setOpen(opening ? card.field.key : null);
    if (opening && card.options === null) void loadValues(card);
  }

  async function copy(dax: string) {
    try {
      await copyText(dax);
      showToast("Código copiado.");
    } catch {
      showToast("Não foi possível copiar. Abra o Filtro de dados no Power BI, no fim da lista.", "error");
    }
  }

  if (!filter || !cards) return error ? <p className="auth-error" role="alert">{error}</p> : <p className="df-hint">Lendo os filtros do relatório...</p>;
  if (filter.configured_on_dataset_id != null) return <p className="df-hint">Este modelo já tem filtro de dados em outro cadastro dele. Configure por lá.</p>;
  if (filter.has_role_mapping && !filter.enabled) {
    return <p className="df-hint">Este modelo tem funções mapeadas em Segurança dos dados. Tire o mapeamento antes de usar o filtro.</p>;
  }

  const shown = cards.filter((card) => showAll || card.onPage);
  const hidden = cards.length - shown.length;
  const blocks = filter.table_dax?.length ? filter.table_dax : filter.fields.map((f) => ({ table: f.label, dax: f.dax }));

  return (
    <div className="pbf" role="group" aria-label={`Filtros de ${subject.name}`}>
      <p className="df-hint">
        Marque o que {subject.name} pode ver. Sem marcar nada, vê tudo. <span role="status">{status === "saving" ? "Aplicando..." : status === "saved" ? "Aplicado." : ""}</span>
      </p>

      {confirming && (
        <div className="df-item">
          <p className="df-warning" role="alert">
            {filter.enabled
              ? "Este filtro é novo neste modelo: ele só funciona depois de colar o código dele no Power BI e publicar."
              : "É o primeiro filtro deste modelo. Ele só começa a valer depois que a função for publicada no Power BI: até lá, todos com acesso continuam vendo tudo. As miniaturas são apagadas."}
          </p>
          <div className="df-actions">
            <button type="button" className="btn btn-primary btn-sm" onClick={() => { setConfirming(null); save(); }}>Aplicar</button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => { update(confirming); setConfirming(null); }}>Desfazer</button>
          </div>
        </div>
      )}

      {filter.enabled && filter.active === false && (
        <PendingFilter
          datasetId={datasetId}
          onChecked={(next) => {
            latest.current = { ...latest.current, filter: next };
            setFilter(next);
            onSaved(next);
          }}
        />
      )}

      {(published || (filter.enabled && filter.active === false)) && (
        <div className="df-item">
          <p className="df-hint">Falta o passo no Power BI: na função <strong>{filter.role_name}</strong>, cole o código e publique.</p>
          {blocks.map((block) => (
            <button key={block.table} type="button" className="btn btn-secondary btn-sm df-start" onClick={() => void copy(block.dax)}>
              Copiar código da tabela {block.table}
            </button>
          ))}
        </div>
      )}

      {shown.length === 0 && <p className="df-hint">Nenhum filtro encontrado neste relatório.</p>}
      {shown.map((card) => {
        const isOpen = open === card.field.key;
        const needle = card.search.trim().toLowerCase();
        const values = (card.options ?? []).filter((v) => !needle || v.toLowerCase().includes(needle));
        const id = `pbf-${card.field.key}`;
        return (
          <section key={card.field.key} className={`pbf-card${touched(card) ? " pbf-card-on" : ""}`}>
            <div className="pbf-top">
              <button type="button" className="pbf-head" aria-expanded={isOpen} aria-controls={id} onClick={() => toggle(card)}>
                <span>
                  <strong>{card.field.label}</strong>
                  <span className="pbf-summary">{summary(card)}</span>
                </span>
                <span className="material-symbols-outlined" aria-hidden="true">{isOpen ? "expand_less" : "expand_more"}</span>
              </button>
              {touched(card) && (
                <button type="button" className="pbf-clear" title="Limpar filtro" aria-label={`Limpar o filtro ${card.field.label}`} onClick={() => change(card.field.key, { all: false, selected: [] })}>
                  <span className="material-symbols-outlined" aria-hidden="true">ink_eraser</span>
                </button>
              )}
            </div>
            {isOpen && (
              <div id={id} className="pbf-body">
                {(card.options?.length ?? 0) > 8 && (
                  <input className="input" type="search" placeholder="Pesquisar" aria-label={`Pesquisar em ${card.field.label}`} value={card.search} onChange={(e) => patch(card.field.key, { search: e.target.value })} />
                )}
                {card.options === null ? (
                  <p className="df-hint">Carregando...</p>
                ) : (
                  <div className="df-options">
                    <label className="df-check">
                      <input type="checkbox" checked={card.all} onChange={(e) => change(card.field.key, { all: e.target.checked, selected: [] })} />
                      Selecionar tudo
                    </label>
                    {values.map((value) => (
                      <label key={value} className="df-check">
                        <input
                          type="checkbox"
                          checked={card.all || card.selected.includes(value)}
                          onChange={() => {
                            // Desmarcar um com tudo selecionado deixa os outros marcados, como no Power BI
                            const base = card.all ? (card.options ?? []) : card.selected;
                            const selected = base.includes(value) ? base.filter((v) => v !== value) : [...base, value];
                            change(card.field.key, { all: false, selected });
                          }}
                        />
                        {value}
                      </label>
                    ))}
                  </div>
                )}
                {card.message && <p className="df-hint" role="status">{card.message}</p>}
                {card.truncated && <p className="df-hint">A lista mostra os primeiros 1000 valores.</p>}
                {card.field.column && (
                  <details>
                    <summary className="df-hint">Falta um valor na lista?</summary>
                    <div className="df-add-value">
                      <input className="input" aria-label={`Novo valor de ${card.field.label}`} placeholder="Igual ao que está no modelo" maxLength={200} value={card.typed} onChange={(e) => patch(card.field.key, { typed: e.target.value })} />
                      <button type="button" className="btn btn-secondary btn-sm" disabled={!card.typed.trim()} onClick={() => void loadValues(card, { add: card.typed })}>Acrescentar</button>
                      <button type="button" className="btn btn-ghost btn-sm" onClick={() => void loadValues(card, { reload: true })}>Atualizar lista</button>
                    </div>
                  </details>
                )}
              </div>
            )}
          </section>
        );
      })}
      {hidden > 0 && (
        <button type="button" className="btn btn-ghost btn-sm df-start" onClick={() => setShowAll(true)}>
          + Outras colunas do modelo ({hidden})
        </button>
      )}
      {notice && <p className="df-hint">{notice}</p>}
      {error && <p className="auth-error" role="alert">{error}</p>}
    </div>
  );
}
