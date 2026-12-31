import { useEffect, useState } from "react";
import { extractErrorMessage } from "../../api/client";
import * as filterApi from "../../api/dataFilter";
import type { BlockedPerson, DataFilter, FilterFieldInfo, FilterValue } from "../../api/dataFilter";
import { useToast } from "../../context/ToastContext";
import { copyText } from "../../utils/clipboard";
import PendingFilter from "./PendingFilter";
import SubjectFilterEditor, { type FilterSubject } from "./SubjectFilterEditor";

interface SectionProps {
  datasetId: number;
  /** Muda quando o filtro é gravado fora daqui, para ler de novo */
  version?: number;
  onSaved?: (next: DataFilter) => void;
  /** Quem já está na lista de cima ("user:5", "group:7"): não repete aqui */
  listed?: string[];
}

/** Visão do filtro de dados do modelo inteiro, recolhida no fim do painel. Carrega quando é aberta. */
export default function DataFilterSection(props: SectionProps) {
  const [opened, setOpened] = useState(false);
  return (
    <details className="rpt-schedule" onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && setOpened(true)}>
      <summary>Filtro de dados no Power BI</summary>
      {opened && <DataFilterOverview {...props} />}
    </details>
  );
}

interface Holder extends FilterSubject {
  lines: string[];
}

function holders(filter: DataFilter): Holder[] {
  const found = new Map<string, Holder>();
  const byField = new Map<string, FilterValue[]>();
  for (const row of filter.values) {
    const id = `${row.group_id ?? ""}:${row.user_id ?? ""}`;
    if (!found.has(id)) {
      found.set(id, { kind: row.group_id != null ? "group" : "user", id: (row.group_id ?? row.user_id) as number, name: row.subject_name, lines: [] });
    }
    const key = `${id}:${row.field_key}`;
    byField.set(key, [...(byField.get(key) ?? []), row]);
  }
  for (const [id, holder] of found) {
    holder.lines = filter.fields.flatMap((field) => {
      const rows = byField.get(`${id}:${field.key}`);
      return rows ? [`${field.label}: ${rows.some((r) => r.all_values) ? "todos" : rows.map((r) => r.value).join(", ")}`] : [];
    });
  }
  return [...found.values()];
}

function DataFilterOverview({ datasetId, version, onSaved, listed = [] }: SectionProps) {
  const { showToast } = useToast();
  const [filter, setFilter] = useState<DataFilter | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [role, setRole] = useState("");
  const [blocked, setBlocked] = useState<BlockedPerson[] | null>(null);
  const [editing, setEditing] = useState<FilterSubject | null>(null);
  const [confirmingOff, setConfirmingOff] = useState(false);
  const [removing, setRemoving] = useState<FilterFieldInfo | null>(null);

  function apply(next: DataFilter) {
    setFilter(next);
    setRole(next.role_name ?? "");
    setError(null);
    if (!next.enabled) {
      setBlocked(null);
      return;
    }
    filterApi
      .listBlockedPeople(datasetId)
      .then(setBlocked)
      .catch(() => setBlocked(null));
  }

  async function load() {
    try {
      apply(await filterApi.getDataFilter(datasetId));
    } catch (err) {
      setError(extractErrorMessage(err) || "Não foi possível ler o filtro de dados.");
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId, version]);

  async function write(change: (input: filterApi.DataFilterInput) => filterApi.DataFilterInput, message: string) {
    if (!filter) return;
    try {
      const next = await filterApi.saveDataFilter(datasetId, change(filterApi.toInput(filter)));
      showToast(message);
      apply(next);
      onSaved?.(next);
    } catch (err) {
      setError(extractErrorMessage(err) || "Não foi possível salvar o filtro de dados.");
    }
  }

  async function turnOff() {
    setConfirmingOff(false);
    try {
      await filterApi.deleteDataFilter(datasetId);
      showToast("Filtro de dados desativado.");
      const next = await filterApi.getDataFilter(datasetId);
      apply(next);
      onSaved?.(next);
    } catch (err) {
      setError(extractErrorMessage(err) || "Não foi possível desativar o filtro de dados.");
    }
  }

  async function copy(dax: string) {
    try {
      await copyText(dax);
      showToast("Código copiado.");
    } catch {
      showToast("Não foi possível copiar. Abra \"Ver código\", selecione e copie.", "error");
    }
  }

  if (!filter) return error ? <p className="auth-error" role="alert">{error}</p> : <p className="df-hint">Carregando...</p>;
  if (filter.configured_on_dataset_id != null) return <p className="df-hint">Este modelo já tem filtro de dados em outro cadastro dele. Configure por lá.</p>;
  if (!filter.enabled) return <p className="df-hint">Desativado. Ele liga quando você define o filtro de um grupo ou pessoa.</p>;

  const blocks = filter.table_dax?.length ? filter.table_dax : filter.fields.map((f) => ({ table: f.label, dax: f.dax }));
  const others = holders(filter).filter((h) => !listed.includes(`${h.kind}:${h.id}`));

  return (
    <div className="df-section">
      {filter.has_role_mapping && (
        <p className="auth-error" role="alert">Há funções mapeadas em Segurança dos dados junto com o filtro, e por isso ninguém abre. Tire o mapeamento.</p>
      )}
      {filter.active === false && (
        <PendingFilter
          datasetId={datasetId}
          onChecked={(next) => {
            apply(next);
            onSaved?.(next);
          }}
        />
      )}

      <p className="df-hint">Feito uma vez no Power BI Desktop (e de novo só quando criar um filtro novo):</p>
      <ol className="df-steps">
        <li>
          Em Modelagem, Gerenciar funções, crie a função <strong>{filter.role_name}</strong>.
        </li>
        {blocks.map((block) => (
          <li key={block.table}>
            <span>Na tabela <strong>{block.table}</strong>, cole o código.</span>{" "}
            <button type="button" className="btn btn-secondary btn-sm" aria-label={`Copiar o código de ${block.table}`} onClick={() => void copy(block.dax)}>
              Copiar código
            </button>
          </li>
        ))}
        <li>Publique o relatório.</li>
      </ol>

      {others.length > 0 && (
        <>
          <h4 className="df-title">Também limitados neste modelo</h4>
          {others.map((holder) => (
            <div key={`${holder.kind}:${holder.id}`}>
              <div className="df-row df-value">
                <span>
                  <strong>{holder.kind === "group" ? `Grupo ${holder.name}` : holder.name}</strong>
                  <br />
                  {holder.lines.join(" · ")}
                </span>
                <button type="button" className="btn btn-ghost btn-sm" aria-label={`Editar o filtro de ${holder.name}`} onClick={() => setEditing(holder)}>
                  Editar
                </button>
              </div>
              {editing?.kind === holder.kind && editing.id === holder.id && (
                <SubjectFilterEditor
                  datasetId={datasetId}
                  subject={editing}
                  onSaved={(next) => {
                    apply(next);
                    onSaved?.(next);
                  }}
                />
              )}
            </div>
          ))}
        </>
      )}

      {blocked && blocked.length > 0 && (
        <>
          <h4 className="df-title">Não conseguem abrir</h4>
          <ul className="df-blocked">
            {blocked.map((person) => (
              <li key={person.user_id}>
                <strong>{person.name}</strong>
                <div className="df-hint">{person.reason}</div>
              </li>
            ))}
          </ul>
        </>
      )}

      <details>
        <summary className="df-hint">Ver código, mudar o nome da função ou desativar</summary>
        <div className="df-section">
          <label className="field">
            Nome da função no modelo
            <input className="input" value={role} onChange={(e) => setRole(e.target.value)} />
          </label>
          {role.trim() !== (filter.role_name ?? "") && role.trim() !== "" && (
            <button type="button" className="btn btn-secondary btn-sm df-start" onClick={() => void write((input) => ({ ...input, role_name: role.trim() }), "Nome da função salvo.")}>
              Salvar nome
            </button>
          )}
          {blocks.map((block) => (
            <pre key={block.table} className="df-dax" aria-label={`Código da tabela ${block.table}`}>{block.dax}</pre>
          ))}
          {filter.fields.length > 1 &&
            filter.fields.map((field) => (
              <div key={field.key} className="df-row">
                <span>Filtro {field.label}</span>
                <button type="button" className="btn btn-ghost btn-sm" aria-label={`Remover o filtro ${field.label}`} onClick={() => setRemoving(field)}>
                  Remover
                </button>
              </div>
            ))}
          {removing && (
            <Confirm
              message={`Os limites de ${removing.label} são apagados. Tire também o código dele da função no modelo, senão a tabela passa a vir vazia.`}
              confirmLabel="Remover filtro"
              onConfirm={() => {
                const key = removing.key;
                setRemoving(null);
                void write(
                  (input) => ({ ...input, fields: input.fields.filter((f) => f.key !== key), values: input.values.filter((v) => v.field_key !== key) }),
                  "Filtro removido.",
                );
              }}
              onCancel={() => setRemoving(null)}
            />
          )}
          {confirmingOff ? (
            <Confirm
              message="Os limites de todos os grupos e pessoas são apagados e todos voltam a ver tudo. Se a função continuar no modelo, o relatório vem vazio."
              confirmLabel="Desativar"
              onConfirm={() => void turnOff()}
              onCancel={() => setConfirmingOff(false)}
            />
          ) : (
            <button type="button" className="btn btn-ghost btn-sm df-start" onClick={() => setConfirmingOff(true)}>
              Desativar o filtro
            </button>
          )}
        </div>
      </details>
      {error && <p className="auth-error" role="alert">{error}</p>}
    </div>
  );
}

/** Confirmação no próprio painel, sem janela por cima */
function Confirm({ message, confirmLabel, onConfirm, onCancel }: { message: string; confirmLabel: string; onConfirm: () => void; onCancel: () => void }) {
  return (
    <div className="df-item">
      <p className="df-warning" role="alert">{message}</p>
      <div className="df-actions">
        <button type="button" className="btn btn-danger btn-sm" onClick={onConfirm}>{confirmLabel}</button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={onCancel}>Cancelar</button>
      </div>
    </div>
  );
}
