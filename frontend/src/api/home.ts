import { api } from "./client";
import type { CatalogItem } from "./workspaceCatalog";

/** Um relatorio da tela inicial. A colecao e uma coleção que a pessoa acessa e e por ela que o relatorio se abre. */
export interface HomeReportEntry {
  id: number;
  name: string;
  collection_id: number;
  collection_name: string;
  collection_icon: string | null;
  collection_color: string | null;
  thumbnail_url: string | null;
  display_type: string;
  /** Importado que ainda nao recebeu acesso nenhum */
  pending?: boolean;
  /** Falso para quem so o ve pelo catalogo de relatorios: administra, mas nao abre */
  can_open?: boolean;
  /** Continua só no catálogo (Raiz) */
  in_root?: boolean;
  /** Sumiu do Power BI na última sincronização */
  missing?: boolean;
  dataset_id?: number | null;
  dataset_name?: string | null;
  can_share?: boolean;
  can_folders?: boolean;
  can_security?: boolean;
  can_refresh?: boolean;
  can_history?: boolean;
}

export interface AboutItem {
  item: CatalogItem;
  connection_name: string | null;
  last_refresh_at: string | null;
  next_refresh_at: string | null;
  last_refresh_status: string | null;
  show_access: boolean;
}

export async function getAbout(reportId: number): Promise<AboutItem> {
  const { data } = await api.get(`/home/about/report/${reportId}`);
  return data;
}

/** Contas do Power BI que a pessoa pode sincronizar */
export async function listSyncConnections(): Promise<{ id: number; name: string }[]> {
  const { data } = await api.get("/home/sync-connections");
  return data;
}

export async function recordCollectionView(workspaceId: number): Promise<void> {
  await api.post(`/home/collections/${workspaceId}/view`);
}

/** Todos os relatorios que a pessoa ve pelo acesso as colecoes */
export async function listReports(): Promise<HomeReportEntry[]> {
  const { data } = await api.get("/home/reports");
  return data;
}

/** Os relatorios que a pessoa abriu por ultimo */
export async function listRecentReports(): Promise<HomeReportEntry[]> {
  const { data } = await api.get("/home/recent");
  return data;
}

/** Os mais abertos nos ultimos 30 dias entre os que a pessoa ve */
export async function listRecommendedReports(): Promise<HomeReportEntry[]> {
  const { data } = await api.get("/home/recommended");
  return data;
}
