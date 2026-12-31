import { api } from "./client";

export interface FilterField {
  key: string;
  label: string;
  /** Tabela e coluna do modelo (campos antigos não têm) */
  table?: string | null;
  column?: string | null;
}

export interface FilterFieldInfo extends FilterField {
  /** DAX pronto para a função do modelo, montado pelo servidor */
  dax: string;
}

export interface FilterValueInput {
  group_id: number | null;
  user_id: number | null;
  field_key: string;
  value: string | null;
  all_values: boolean;
}

export interface FilterValue extends FilterValueInput {
  subject_name: string;
  subject_email: string | null;
}

export interface DataFilter {
  dataset_id: number;
  name: string;
  enabled: boolean;
  /** Falso: a função ainda não foi publicada no Power BI e o filtro não vale */
  active?: boolean;
  role_name: string | null;
  fields: FilterFieldInfo[];
  /** Um DAX por tabela, com os campos dela ligados por && */
  table_dax?: { table: string; dax: string }[];
  values: FilterValue[];
  requires_identity: boolean | null;
  reports_count: number;
  has_role_mapping: boolean;
  /** O mesmo modelo do Power BI já tem filtro em outro cadastro dele */
  configured_on_dataset_id: number | null;
  /** Só na resposta de gravar: miniaturas apagadas porque mostravam todos os dados */
  thumbnails_removed?: number;
}

export interface DataFilterInput {
  role_name: string;
  fields: FilterField[];
  values: FilterValueInput[];
}

export interface BlockedPerson {
  user_id: number;
  name: string;
  email: string;
  reason: string;
}

export async function getDataFilter(datasetId: number): Promise<DataFilter> {
  const { data } = await api.get(`/catalog/datasets/${datasetId}/data-filter`);
  return data;
}

/** Pergunta ao Power BI se a função já foi publicada */
export async function checkDataFilter(datasetId: number): Promise<DataFilter> {
  const { data } = await api.post(`/catalog/datasets/${datasetId}/data-filter/check`);
  return data;
}

export async function saveDataFilter(datasetId: number, input: DataFilterInput): Promise<DataFilter> {
  const { data } = await api.put(`/catalog/datasets/${datasetId}/data-filter`, input);
  return data;
}

export async function deleteDataFilter(datasetId: number): Promise<void> {
  await api.delete(`/catalog/datasets/${datasetId}/data-filter`);
}

export async function listBlockedPeople(datasetId: number): Promise<BlockedPerson[]> {
  const { data } = await api.get(`/catalog/datasets/${datasetId}/data-filter/blocked`);
  return data;
}

export interface FilterColumn {
  table: string;
  column: string;
  /** Quantos valores a lista guardada tem (nulo = ainda não carregada) */
  saved: number | null;
  /** Páginas do relatório com um segmentador (filtro na tela) desta coluna */
  slicer_pages?: string[];
}

export interface ColumnValues {
  values: string[];
  truncated: boolean;
  message: string | null;
}

export async function listColumns(datasetId: number): Promise<{ columns: FilterColumn[]; message: string | null; slicers_read?: boolean }> {
  const { data } = await api.get(`/catalog/datasets/${datasetId}/data-filter/columns`);
  return data;
}

export async function columnValues(
  datasetId: number,
  input: { table: string; column: string; reload?: boolean; add?: string },
): Promise<ColumnValues> {
  const { data } = await api.post(`/catalog/datasets/${datasetId}/data-filter/values`, input);
  return data;
}

/** A configuração gravada no formato de gravar de novo */
export function toInput(filter: DataFilter): DataFilterInput {
  return {
    role_name: filter.role_name ?? "",
    fields: filter.fields.map(({ key, label, table, column }) => ({ key, label, ...(table && column ? { table, column } : {}) })),
    values: filter.values.map(({ group_id, user_id, field_key, value, all_values }) => ({ group_id, user_id, field_key, value, all_values })),
  };
}
