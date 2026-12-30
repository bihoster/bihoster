import { useEffect, useState } from "react";
import { extractErrorMessage } from "../../api/client";
import * as filterApi from "../../api/dataFilter";
import type { BlockedPerson, DataFilter, FilterField, FilterValue } from "../../api/dataFilter";
import * as groupsApi from "../../api/groups";
import type { Group } from "../../api/groups";
import * as usersApi from "../../api/users";
import type { UserDirectoryEntry } from "../../api/users";
import { useToast } from "../../context/ToastContext";
import { copyText } from "../../utils/clipboard";

// Os mesmos limites do servidor, que confere tudo de novo
const MAX_FIELDS = 10;
const MAX_VALUE_LENGTH = 200;
const KEY_PATTERN = /^[a-z][a-z0-9_]{0,39}$/;

/** Chave do campo sugerida a partir do nome: minúsculas, sem acento, com _ entre as palavras. */
export function keyFromLabel(label: string): string {
  return label
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^[^a-z]+/, "")
    .slice(0, 40)
    .replace(/_+$/, "");
}

/** Dois campos na mesma tabela viram uma expressão só, ligada por && (o || fica só dentro de cada campo) */
function sameTableExample(first: string, second: string): string {
  const part = (key: string) => {
    const column = key[0].toUpperCase() + key.slice(1);
    return `(CONTAINSSTRINGEXACT(d, "|${key}:*|") || CONTAINSSTRINGEXACT(d, "|${key}:" & Tabela[${column}] & "|"))`;
  };
  return `VAR d = CUSTOMDATA()\nRETURN\n    ${part(first)}\n    && ${part(second)}`;
}

function subjectLabel(row: FilterValue): string {
  return row.group_id != null ? `Grupo ${row.subject_name}` : `${row.subject_name}${row.subject_email ? ` (${row.subject_email})` : ""}`;
}

function rowKey(row: FilterValue): string {
  return JSON.stringify([row.group_id, row.user_id, row.field_key, row.value, row.all_values]);
}

interface SectionProps {
  datasetId: number;
  /** Avisa quem contém a seção que há algo não salvo, para confirmar antes de fechar */
  onDirtyChange?: (dirty: boolean) => void;
  /** Depois de gravar ou desativar */
  onSaved?: (filter: DataFilter) => void;
}

/** "Filtro de dados" no fim do painel Gerenciar permissões e da janela Segurança do modelo, só para quem pode configurar a
 * segurança do modelo. Carrega quando a seção é aberta pela primeira vez. */
export default function DataFilterSection(props: SectionProps) {
  const [opened, setOpened] = useState(false);
  return (
    <details className="rpt-schedule" onToggle={(e) => (e.currentTarget as HTMLDetailsElement).open && setOpened(true)}>
      <summary>Filtro de dados</summary>
      {opened && <DataFilterEditor {...props} />}
    </details>
  );
}

function DataFilterEditor({ datasetId, onDirtyChange, onSaved }: SectionProps) {
  const { showToast } = useToast();
  const [filter, setFilter] = useState<DataFilter | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [editing, setEditing] = useState(false);
  const [role, setRole] = useState("");
  const [fields, setFields] = useState<FilterField[]>([]);
  const [values, setValues] = useState<FilterValue[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [users, setUsers] = useState<UserDirectoryEntry[]>([]);
  const [blocked, setBlocked] = useState<BlockedPerson[] | null>(null);
  const [blockedError, setBlockedError] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [confirmingOff, setConfirmingOff] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Campos já gravados que foram removidos: o DAX deles continua publicado no modelo até alguém tirar
  const [removedSaved, setRemovedSaved] = useState<FilterField[]>([]);
  // "Todos os valores" para o grupo padrão espera confirmação
  const [confirmingAll, setConfirmingAll] = useState<FilterValue | null>(null);

  const [fieldLabel, setFieldLabel] = useState("");
  const [fieldKey, setFieldKey] = useState("");
  const [keyTouched, setKeyTouched] = useState(false);

  const [subject, setSubject] = useState("");
  const [valueField, setValueField] = useState("");
  const [valueText, setValueText] = useState("");
  const [allValues, setAllValues] = useState(false);

  // Digitado e não adicionado também se perde: conta como mudança não salva
  const pendingValue = valueText.trim() !== "" || allValues;
  const pendingField = fieldLabel.trim() !== "" || fieldKey.trim() !== "";
  const unsaved = dirty || pendingValue || pendingField;

  useEffect(() => {
    onDirtyChange?.(unsaved);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [unsaved]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => () => onDirtyChange?.(false), []);

  function apply(next: DataFilter) {
    setFilter(next);
    setRole(next.role_name ?? "");
    setFields(next.fields.map(({ key, label }) => ({ key, label })));
    setValues(next.values);
    setEditing(next.enabled);
    setDirty(false);
    setConfirmingOff(false);
    setConfirmingAll(null);
    setFieldLabel("");
    setFieldKey("");
    setKeyTouched(false);
    setValueText("");
    setAllValues(false);
    if (next.enabled) void loadBlocked();
    else setBlocked(null);
  }

  async function loadBlocked() {
    setBlockedError(false);
    try {
      setBlocked(await filterApi.listBlockedPeople(datasetId));
    } catch {
      setBlocked(null);
      setBlockedError(true);
    }
  }

  async function load() {
    try {
      const [next, groupList, userList] = await Promise.all([
        filterApi.getDataFilter(datasetId),
        groupsApi.listGroups().catch(() => [] as Group[]),
        usersApi.listUsers().catch(() => [] as UserDirectoryEntry[]),
      ]);
      setGroups(groupList);
      setUsers(userList);
      apply(next);
    } catch (err) {
      setLoadError(extractErrorMessage(err) || "Não foi possível ler o filtro de dados.");
    }
  }

  // Este componente só é montado com a seção aberta: lê uma vez por modelo
  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [datasetId]);

  function addField() {
    const label = fieldLabel.trim();
    const key = fieldKey.trim();
    if (!label) return setError("Digite o nome do campo.");
    if (!KEY_PATTERN.test(key)) return setError("A chave usa letras minúsculas sem acento, números e _, começando por letra.");
    if (fields.some((f) => f.key === key)) return setError("Já existe um campo com essa chave.");
    setError(null);
    setRemovedSaved((prev) => prev.filter((f) => f.key !== key));
    setFields((prev) => [...prev, { key, label }]);
    setFieldLabel("");
    setFieldKey("");
    setKeyTouched(false);
    setDirty(true);
  }

  function removeField(key: string) {
    const saved = filter?.fields.find((f) => f.key === key);
    if (saved) setRemovedSaved((prev) => [...prev.filter((f) => f.key !== key), { key, label: saved.label }]);
    setConfirmingAll(null);
    setFields((prev) => prev.filter((f) => f.key !== key));
    setValues((prev) => prev.filter((v) => v.field_key !== key));
    if (valueField === key) setValueField("");
    setDirty(true);
  }

  function addValue() {
    const field = valueField || (fields.length === 1 ? fields[0].key : "");
    if (!subject || !field) return setError("Escolha um grupo ou uma pessoa e o campo.");
    const text = valueText.trim();
    if (!allValues) {
      if (!text) return setError("Digite o valor ou marque Todos os valores.");
      if (text.length > MAX_VALUE_LENGTH) return setError(`O valor passa de ${MAX_VALUE_LENGTH} caracteres.`);
      if (/[|*\p{C}]/u.test(text)) return setError("O valor não pode ter |, * nem caractere de controle. Para liberar tudo, marque Todos os valores.");
    }
    const [kind, rawId] = subject.split(":");
    const id = Number(rawId);
    const group = kind === "g" ? groups.find((g) => g.id === id) : undefined;
    const user = kind === "u" ? users.find((u) => u.id === id) : undefined;
    const row: FilterValue = {
      group_id: kind === "g" ? id : null,
      user_id: kind === "u" ? id : null,
      subject_name: group?.name ?? user?.name ?? subject,
      subject_email: user?.email ?? null,
      field_key: field,
      value: allValues ? null : text,
      all_values: allValues,
    };
    setError(null);
    if (row.all_values && group?.is_default) {
      setConfirmingAll(row);
      return;
    }
    putValue(row);
  }

  function putValue(row: FilterValue) {
    const field = row.field_key;
    setValues((prev) => {
      // "Todos" e valores soltos da mesma pessoa no mesmo campo não convivem: vale o que foi escolhido por último
      const rest = prev.filter(
        (v) => !(v.group_id === row.group_id && v.user_id === row.user_id && v.field_key === field && (row.all_values || v.all_values)),
      );
      return rest.some((v) => rowKey(v) === rowKey(row)) ? rest : [...rest, row];
    });
    setValueText("");
    setAllValues(false);
    setConfirmingAll(null);
    setDirty(true);
  }

  async function save() {
    const name = role.trim();
    if (!name) return setError("Digite o nome da função criada no modelo.");
    if (fields.length === 0) return setError("Adicione ao menos um campo.");
    if (pendingValue) return setError("Há um valor preenchido e não adicionado. Clique em Adicionar valor, ou limpe o campo, antes de salvar.");
    if (pendingField) return setError("Há um campo preenchido e não adicionado. Clique em Adicionar campo, ou limpe o nome, antes de salvar.");
    setSaving(true);
    setError(null);
    try {
      const next = await filterApi.saveDataFilter(datasetId, {
        role_name: name,
        fields,
        values: values.map(({ group_id, user_id, field_key, value, all_values }) => ({ group_id, user_id, field_key, value, all_values })),
      });
      apply(next);
      showToast(
        next.thumbnails_removed
          ? "Filtro de dados salvo. As miniaturas antigas deste modelo foram apagadas, porque mostravam todos os dados."
          : "Filtro de dados salvo.",
      );
      onSaved?.(next);
    } catch (err) {
      setError(extractErrorMessage(err) || "Não foi possível salvar o filtro de dados.");
    } finally {
      setSaving(false);
    }
  }

  async function turnOff() {
    setSaving(true);
    setError(null);
    try {
      await filterApi.deleteDataFilter(datasetId);
      showToast("Filtro de dados desativado.");
      const next = await filterApi.getDataFilter(datasetId);
      setRemovedSaved([]);
      apply(next);
      onSaved?.(next);
    } catch (err) {
      setError(extractErrorMessage(err) || "Não foi possível desativar o filtro de dados.");
    } finally {
      setSaving(false);
    }
  }

  async function copy(dax: string) {
    try {
      await copyText(dax);
      showToast("DAX copiado.");
    } catch {
      showToast("Não foi possível copiar. Selecione o texto e copie.", "error");
    }
  }

  if (loadError) return <p className="auth-error" role="alert">{loadError}</p>;
  if (!filter) return <p className="df-hint">Carregando...</p>;

  const reports = filter.reports_count === 1 ? "o relatório" : `todos os ${filter.reports_count} relatórios`;
  const elsewhere = filter.configured_on_dataset_id != null;
  const mappingBlocks = filter.has_role_mapping && !filter.enabled;

  return (
    <div className="df-section">
      <p className="df-hint">
        Cada grupo e cada pessoa vê só as linhas dos valores liberados aqui. O Power BI aplica o filtro por uma função criada no modelo.
      </p>
      <p className="df-hint">
        Os valores dos grupos e os da própria pessoa se somam; um valor de pessoa não restringe o que o grupo já libera.
      </p>
      <p className="df-warning" role="note">
        Vale para {reports} que {filter.reports_count === 1 ? "usa" : "usam"} este modelo. Quem não tiver valor em todos os campos não abre, nem administradores. Ao salvar,
        as miniaturas desses relatórios são apagadas, porque mostram todos os dados.
      </p>
      <p className="df-warning">Confira com um usuário de teste antes de usar com dados reais.</p>

      {elsewhere && <p className="df-hint">Este modelo já tem filtro de dados em outro cadastro dele. Configure por lá.</p>}
      {!elsewhere && mappingBlocks && (
        <p className="df-hint">
          Este modelo tem funções mapeadas em Segurança dos dados. Tire o mapeamento antes de ligar o filtro: os dois não podem ser usados juntos.
        </p>
      )}
      {filter.enabled && filter.has_role_mapping && (
        <p className="auth-error" role="alert">
          Este modelo tem filtro de dados e funções mapeadas ao mesmo tempo, e por isso ninguém abre. Tire o mapeamento em Segurança dos dados.
        </p>
      )}
      {filter.enabled && filter.requires_identity === false && (
        <p className="auth-error" role="alert">
          O Power BI informa que este modelo não exige identidade, então os relatórios ficam bloqueados. Crie a função no modelo, publique e
          sincronize de novo.
        </p>
      )}

      {!editing && !elsewhere && !mappingBlocks && (
        <button type="button" className="btn btn-secondary btn-sm df-start" onClick={() => setEditing(true)}>
          Ativar filtro de dados
        </button>
      )}

      {editing && !elsewhere && (
        <>
          <label className="field">
            Nome da função no modelo
            <input
              className="input"
              value={role}
              placeholder="Ex: Filtro do portal"
              onChange={(e) => {
                setRole(e.target.value);
                setDirty(true);
              }}
            />
          </label>

          <h4 className="df-title">Campos</h4>
          {fields.length === 0 && <p className="df-hint">Nenhum campo ainda. Um campo é o que se filtra, como Empresa ou Região.</p>}
          {fields.map((field) => {
            const dax = filter.fields.find((f) => f.key === field.key)?.dax;
            return (
              <div key={field.key} className="df-item">
                <div className="df-row">
                  <span>
                    <strong>{field.label}</strong> <code>{field.key}</code>
                  </span>
                  <button type="button" className="btn btn-ghost btn-sm" aria-label={`Remover o campo ${field.label}`} onClick={() => removeField(field.key)}>
                    Remover
                  </button>
                </div>
                {dax ? (
                  <>
                    <pre className="df-dax" aria-label={`DAX do campo ${field.label}`}>{dax}</pre>
                    <button type="button" className="btn btn-ghost btn-sm df-start" aria-label={`Copiar o DAX de ${field.label}`} onClick={() => void copy(dax)}>
                      Copiar DAX
                    </button>
                  </>
                ) : (
                  <p className="df-hint">Salve para ver o DAX deste campo.</p>
                )}
              </div>
            );
          })}
          {filter.fields.length > 0 && (
            <p className="df-hint">
              Cole cada DAX na função, na tabela filtrada por aquele campo, trocando o nome da tabela e da coluna pelos do seu modelo.
            </p>
          )}
          {filter.fields.length > 0 && (
            <p className="df-warning">
              Dois campos na mesma tabela precisam ser combinados com &amp;&amp; (E), nunca com || entre campos.
            </p>
          )}
          {filter.fields.length > 1 && (
            <>
              <p className="df-hint">Exemplo com os dois primeiros campos na mesma tabela:</p>
              <pre className="df-dax" aria-label="Exemplo de dois campos na mesma tabela">
                {sameTableExample(filter.fields[0].key, filter.fields[1].key)}
              </pre>
            </>
          )}
          {removedSaved.length > 0 && (
            <p className="df-warning" role="status">
              Campo removido: {removedSaved.map((f) => f.label).join(", ")}. Tire também o DAX dele da função no modelo, senão a tabela
              passa a vir vazia.
            </p>
          )}
          {fields.length < MAX_FIELDS && (
            <div className="df-add">
              <label className="field">
                Nome do campo
                <input
                  className="input"
                  value={fieldLabel}
                  placeholder="Ex: Empresa"
                  maxLength={80}
                  onChange={(e) => {
                    setFieldLabel(e.target.value);
                    if (!keyTouched) setFieldKey(keyFromLabel(e.target.value));
                  }}
                />
              </label>
              <label className="field">
                Chave
                <input
                  className="input"
                  value={fieldKey}
                  maxLength={40}
                  onChange={(e) => {
                    setFieldKey(e.target.value);
                    setKeyTouched(true);
                  }}
                />
              </label>
              <button type="button" className="btn btn-secondary btn-sm df-start" onClick={addField}>
                Adicionar campo
              </button>
            </div>
          )}

          <h4 className="df-title">Valores por grupo ou pessoa</h4>
          {values.length === 0 && <p className="df-hint">Nenhum valor liberado: ninguém abre os relatórios deste modelo.</p>}
          {values.map((row) => {
            const label = fields.find((f) => f.key === row.field_key)?.label ?? row.field_key;
            const shown = row.all_values ? "todos os valores" : row.value;
            return (
              <div key={rowKey(row)} className="df-row df-value">
                <span>
                  <strong>{subjectLabel(row)}</strong>
                  <br />
                  {label}: {shown}
                </span>
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  aria-label={`Remover ${shown} de ${row.subject_name} em ${label}`}
                  onClick={() => {
                    setValues((prev) => prev.filter((v) => rowKey(v) !== rowKey(row)));
                    setDirty(true);
                  }}
                >
                  Remover
                </button>
              </div>
            );
          })}
          {fields.length > 0 && (
            <div className="df-add">
              <label className="field">
                Grupo ou pessoa
                <select className="input" value={subject} onChange={(e) => setSubject(e.target.value)}>
                  <option value="">Escolha</option>
                  <optgroup label="Grupos">
                    {groups.map((g) => (
                      <option key={g.id} value={`g:${g.id}`}>{g.name}</option>
                    ))}
                  </optgroup>
                  <optgroup label="Pessoas">
                    {users.map((u) => (
                      <option key={u.id} value={`u:${u.id}`}>{u.name} ({u.email})</option>
                    ))}
                  </optgroup>
                </select>
              </label>
              <label className="field">
                Campo
                <select className="input" value={valueField || (fields.length === 1 ? fields[0].key : "")} onChange={(e) => setValueField(e.target.value)}>
                  <option value="">Escolha</option>
                  {fields.map((f) => (
                    <option key={f.key} value={f.key}>{f.label}</option>
                  ))}
                </select>
              </label>
              <label className="field">
                Valor
                <input
                  className="input"
                  value={allValues ? "" : valueText}
                  disabled={allValues}
                  maxLength={MAX_VALUE_LENGTH}
                  placeholder="Igual ao que está no modelo"
                  onChange={(e) => setValueText(e.target.value)}
                />
              </label>
              <label className="df-check">
                <input type="checkbox" checked={allValues} onChange={(e) => setAllValues(e.target.checked)} />
                Todos os valores
              </label>
              <button type="button" className="btn btn-secondary btn-sm df-start" onClick={addValue}>
                Adicionar valor
              </button>
            </div>
          )}
          {confirmingAll && (
            <div className="df-item" role="alertdialog" aria-label="Liberar todos os valores para o grupo padrão">
              <p className="df-warning">
                Todo usuário entra no grupo {confirmingAll.subject_name}. Liberar todos os valores para ele libera esse campo inteiro
                para qualquer pessoa que veja os relatórios deste modelo.
              </p>
              <div className="df-actions">
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => putValue(confirmingAll)}>
                  Liberar para todos
                </button>
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirmingAll(null)}>
                  Não liberar
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {filter.enabled && !elsewhere && (
        <>
          <h4 className="df-title">Quem ficaria sem abrir</h4>
          {dirty && <p className="df-hint">A lista é do que está salvo. Salve para conferir as mudanças.</p>}
          {blockedError && <p className="auth-error" role="alert">Não foi possível conferir quem ficaria sem abrir.</p>}
          {!blockedError && blocked === null && <p className="df-hint">Conferindo...</p>}
          {blocked?.length === 0 && <p className="df-hint">Todos que veem os relatórios deste modelo conseguem abrir.</p>}
          {blocked && blocked.length > 0 && (
            <ul className="df-blocked">
              {blocked.map((person) => (
                <li key={person.user_id}>
                  <strong>{person.name}</strong> ({person.email})
                  <div className="df-hint">{person.reason}</div>
                </li>
              ))}
            </ul>
          )}
        </>
      )}

      {error && <p className="auth-error" role="alert">{error}</p>}

      {unsaved && editing && !elsewhere && (
        <p className="df-warning" role="status">
          Há mudanças não salvas. Elas só valem depois de Salvar filtro.
        </p>
      )}
      {editing && !elsewhere && (
        <div className="df-actions">
          <button type="button" className="btn btn-primary btn-sm" disabled={saving || mappingBlocks} onClick={() => void save()}>
            {saving ? "Salvando..." : "Salvar filtro"}
          </button>
          {!filter.enabled && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => apply(filter)}>
              Cancelar
            </button>
          )}
          {filter.enabled && !confirmingOff && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirmingOff(true)}>
              Desativar filtro
            </button>
          )}
        </div>
      )}
      {confirmingOff && (
        <div className="df-item" role="alertdialog" aria-label="Desativar o filtro de dados">
          <p className="df-warning">
            Os valores serão apagados e os relatórios voltam a abrir sem o filtro do portal: quem vê o relatório pode passar a ver todas as linhas.
          </p>
          <div className="df-actions">
            <button type="button" className="btn btn-secondary btn-sm" disabled={saving} onClick={() => void turnOff()}>
              Confirmar desativação
            </button>
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setConfirmingOff(false)}>
              Manter ligado
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
