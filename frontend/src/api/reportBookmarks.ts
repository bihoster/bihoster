import { api } from "./client";

/** Indicador pessoal: a visao do relatorio (filtros, segmentacoes e pagina) que a pessoa salvou */
export interface ReportBookmark {
  id: number;
  name: string;
  /** Texto do bookmarksManager.capture, devolvido ao applyState sem mexer */
  state: string;
  is_default: boolean;
  created_at: string;
}

export interface NewReportBookmark {
  name: string;
  state: string;
  is_default?: boolean;
}

function base(workspaceId: number, reportId: number) {
  return `/workspaces/${workspaceId}/reports/${reportId}/bookmarks`;
}

export async function listBookmarks(workspaceId: number, reportId: number): Promise<ReportBookmark[]> {
  const response = await api.get<ReportBookmark[]>(base(workspaceId, reportId));
  return response.data;
}

export async function createBookmark(workspaceId: number, reportId: number, data: NewReportBookmark): Promise<ReportBookmark> {
  const response = await api.post<ReportBookmark>(base(workspaceId, reportId), data);
  return response.data;
}

export async function updateBookmark(
  workspaceId: number,
  reportId: number,
  bookmarkId: number,
  data: Partial<NewReportBookmark>,
): Promise<ReportBookmark> {
  const response = await api.put<ReportBookmark>(`${base(workspaceId, reportId)}/${bookmarkId}`, data);
  return response.data;
}

export async function deleteBookmark(workspaceId: number, reportId: number, bookmarkId: number): Promise<void> {
  await api.delete(`${base(workspaceId, reportId)}/${bookmarkId}`);
}
