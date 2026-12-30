import { api } from "./client";

export interface FilterField {
  key: string;
  label: string;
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
  role_name: string | null;
  fields: FilterFieldInfo[];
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
