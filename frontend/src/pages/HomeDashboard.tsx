import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import * as homeApi from "../api/home";
import type { HomeReportEntry } from "../api/home";
import * as reportAccessApi from "../api/reportAccess";
import type { SharedReport } from "../api/reportAccess";
import { useWorkspace } from "../context/WorkspaceContext";
import ReportEntryList from "../components/ReportEntryList";
import HomeReportMenu, { type HomeReportAction } from "../components/HomeReportMenu";
import HomeAccessPanel from "../components/HomeAccessPanel";
import { BulkShareModal, FoldersModal, HistoryModal, type SelectedItem } from "../components/reports/ReportsModals";
import DatasetSecurityModal from "../components/DatasetSecurityModal";
import CatalogSyncModal from "../components/CatalogSyncModal";
import ItemAboutModal, { type AboutTab } from "../components/ItemAboutModal";
import * as catalogApi from "../api/workspaceCatalog";
import NewReportForm from "../components/NewReportForm";
import ThumbnailPickerModal from "../components/ThumbnailPickerModal";
import ConfirmDialog from "../components/ConfirmDialog";
import * as reportsApi from "../api/reports";
import type { Report } from "../api/reports";
import { extractErrorMessage } from "../api/client";
import ViewModeToggle, { type ViewMode } from "../components/ViewModeToggle";
import { SkeletonList } from "../components/Skeleton";
import { useToast } from "../context/ToastContext";
import { useFavorites } from "../context/FavoritesContext";
import { useUrlTab } from "../hooks/useUrlTab";
import KebabMenu from "../components/KebabMenu";
import { safeStorage } from "../utils/safeStorage";

type Tab = "reports" | "recommended" | "recent" | "favorites" | "shared";
const HOME_VIEW_MODE_KEY = "home_view_mode";

const TABS: { key: Tab; label: string; icon: string }[] = [
  { key: "reports", label: "Relatórios", icon: "bar_chart" },
  { key: "recommended", label: "Recomendado", icon: "recommend" },
  { key: "recent", label: "Recentes", icon: "history" },
  { key: "favorites", label: "Favoritos", icon: "star" },
  { key: "shared", label: "Compartilhados", icon: "share" },
];

const TAB_KEYS = TABS.map((t) => t.key);

export default function HomeDashboard() {
  // Aba na URL (?tab=), lembrando a ultima aberta
  const [tab, setTab] = useUrlTab<Tab>(TAB_KEYS, "reports", { storageKey: "home_tab" });
  const [viewMode, setViewMode] = useState<ViewMode>(
    () => (safeStorage.getItem(HOME_VIEW_MODE_KEY) as ViewMode) || "icon"
  );
  const { workspaces } = useWorkspace();
  const navigate = useNavigate();

  // Todos os relatorios que a pessoa ve pelo acesso as colecoes
  const [reports, setReports] = useState<HomeReportEntry[]>([]);
  const [recommended, setRecommended] = useState<HomeReportEntry[]>([]);
  const [recent, setRecent] = useState<HomeReportEntry[]>([]);
  // Relatorios que a pessoa recebeu direto, sem entrar na colecao inteira
  const [shared, setShared] = useState<SharedReport[]>([]);
  // Lista compartilhada com a barra lateral: favoritar/desfavoritar em qualquer lugar atualiza aqui
  const { favorites, favoriteIds, toggleFavorite } = useFavorites();
  const [loading, setLoading] = useState(true);

  const [syncConnections, setSyncConnections] = useState<{ id: number; name: string }[]>([]);
  const [syncing, setSyncing] = useState<{ id: number; name: string } | null>(null);
  // Chaves "report:1" marcadas; nulo = fora do modo de selecao
  const [selected, setSelected] = useState<Set<string> | null>(null);
  const [about, setAbout] = useState<HomeReportEntry | null>(null);
  const [aboutTab, setAboutTab] = useState<AboutTab>("general");
  const [security, setSecurity] = useState<{ id: number; name: string } | null>(null);
  const [history, setHistory] = useState<{ id: number; name: string } | null>(null);
  const [folderItems, setFolderItems] = useState<SelectedItem[] | null>(null);
  const [shareItems, setShareItems] = useState<SelectedItem[] | null>(null);

  const { showToast } = useToast();
  const [editingReport, setEditingReport] = useState<Report | null>(null);
  const [thumbnailReport, setThumbnailReport] = useState<Report | null>(null);
  const [accessEntry, setAccessEntry] = useState<HomeReportEntry | null>(null);
  const [deletingEntry, setDeletingEntry] = useState<HomeReportEntry | null>(null);

  // Os favoritos vem como relatorios soltos; aqui ganham o nome, o icone e a cor da colecao deles. O mesmo relatorio do
  // Power BI favoritado em mais de uma colecao aparece uma vez so.
  const favoriteEntries = useMemo<HomeReportEntry[]>(() => {
    const seen = new Set<string>();
    const unique = favorites.filter((report) => {
      if (!report.pbi_workspace_id || !report.pbi_report_id) return true;
      const key = `${report.powerbi_connection_id ?? ""}|${report.pbi_workspace_id}|${report.pbi_report_id}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    });
    return unique.map((report) => {
      const workspace = workspaces.find((w) => w.id === report.collection_id);
      return {
        id: report.id,
        name: report.name,
        collection_id: report.collection_id,
        collection_name: workspace?.name ?? "",
        collection_icon: workspace?.icon ?? null,
        collection_color: workspace?.color ?? null,
        thumbnail_url: report.thumbnail_url ?? null,
        display_type: report.display_type,
      };
    });
  }, [favorites, workspaces]);

  function changeViewMode(mode: ViewMode) {
    setViewMode(mode);
    safeStorage.setItem(HOME_VIEW_MODE_KEY, mode);
  }

  // Busca de novo as listas (depois de editar, excluir ou mudar a miniatura de um relatorio)
  function loadLists(isCancelled: () => boolean = () => false) {
    return Promise.all([homeApi.listReports(), homeApi.listRecommendedReports(), homeApi.listRecentReports()])
      .then(([all, rec, recentList]) => {
        if (isCancelled()) return;
        setReports(all);
        setRecommended(rec);
        setRecent(recentList);
      })
      .catch(() => {
        if (!isCancelled()) showToast("Não foi possível carregar os dados da página inicial.", "error");
      })
      .finally(() => {
        if (!isCancelled()) setLoading(false);
      });
  }

  function reloadAll() {
    loadLists();
  }

  useEffect(() => {
    let cancelled = false;
    loadLists(() => cancelled);
    homeApi
      .listSyncConnections()
      .then((list) => {
        if (!cancelled) setSyncConnections(Array.isArray(list) ? list : []);
      })
      .catch(() => {});
    // Falhar aqui nao atrapalha a tela inicial: a aba so aparece quando ha relatorios compartilhados
    reportAccessApi
      .listSharedWithMe()
      .then((list) => {
        if (!cancelled) setShared(Array.isArray(list) ? list : []);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Editar, enviar e trocar a miniatura precisam do relatorio completo, que a lista da tela inicial nao traz
  async function startWithFullReport(entry: HomeReportEntry, kind: "edit" | "thumbnail") {
    try {
      const full = await reportsApi.getReport(entry.collection_id, entry.id);
      if (kind === "edit") setEditingReport(full);
      else setThumbnailReport(full);
    } catch (err) {
      showToast(extractErrorMessage(err) || "Não foi possível abrir o relatório.", "error");
    }
  }

  const asSelected = (entry: HomeReportEntry): SelectedItem => ({
    kind: "report",
    id: entry.id,
    name: entry.name,
    in_root: entry.in_root ?? false,
    collection_id: entry.collection_id,
  });

  async function refreshDataset(datasetId: number) {
    try {
      await catalogApi.refreshDataset(datasetId);
      showToast("Atualização pedida ao Power BI.");
    } catch (err) {
      showToast(extractErrorMessage(err) || "Não foi possível pedir a atualização.", "error");
    }
  }

  function handleAction(action: HomeReportAction, entry: HomeReportEntry) {
    if (action === "about") {
      setAboutTab("general");
      setAbout(entry);
    }
    else if (action === "folders") setFolderItems([asSelected(entry)]);
    else if (action === "favorite") toggleFavorite(entry.id);
    else if (action === "access") setAccessEntry(entry);
    else if (action === "delete") setDeletingEntry(entry);
    else startWithFullReport(entry, action);
  }

  async function confirmDelete() {
    const entry = deletingEntry;
    setDeletingEntry(null);
    if (!entry) return;
    try {
      await reportsApi.deleteReport(entry.collection_id, entry.id);
      showToast("Relatório excluído.");
      loadLists();
    } catch (err) {
      showToast(extractErrorMessage(err) || "Não foi possível excluir o relatório.", "error");
    }
  }

  // O que se faz com os dados do relatorio, dentro do Sobre
  function aboutActions(entry: HomeReportEntry) {
    const id = entry.dataset_id;
    if (id == null) return {};
    const model = { id, name: entry.dataset_name ?? entry.name };
    return {
      onRefresh: entry.can_refresh ? () => void refreshDataset(id) : undefined,
      onHistory: entry.can_history ? () => setHistory(model) : undefined,
      onSecurity: entry.can_security ? () => setSecurity(model) : undefined,
    };
  }

  function renderMenu(entry: HomeReportEntry) {
    return (
      <HomeReportMenu
        entry={entry}
        isFavorite={favoriteIds.has(entry.id)}
        onAction={handleAction}
      />
    );
  }

  // Recentes, Recomendado e Favoritos usam os dados completos da lista principal, quando o relatorio esta nela
  const full = (list: HomeReportEntry[]) => list.map((entry) => ({ ...reports.find((r) => r.id === entry.id), ...entry }));

  function toggleSelected(key: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  const chosenReports = reports.filter((r) => selected?.has(`report:${r.id}`));
  const chosen: SelectedItem[] = chosenReports.map(asSelected);
  const canBulkShare = chosenReports.length > 0 && chosenReports.every((r) => r.can_share);
  const canBulkFolders = chosenReports.length > 0 && chosenReports.every((r) => r.can_folders);
  const canSelect = reports.some((r) => r.can_share || r.can_folders);

  function openReport(entry: { id: number; collection_id: number }) {
    navigate(`/collection/${entry.collection_id}/report/${entry.id}`);
  }

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
        <div className="settings-tabs" style={{ maxWidth: "100%", overflowX: "auto", overflowY: "hidden" }}>
          {TABS.filter((t) => t.key !== "shared" || shared.length > 0).map((t) => (
            <button
              key={t.key}
              className={`settings-tab ${tab === t.key ? "settings-tab-active" : ""}`}
              onClick={() => setTab(t.key)}
            >
              <span className="material-symbols-outlined" style={{ fontSize: 18 }} aria-hidden="true">
                {t.icon}
              </span>
              {t.label}
            </button>
          ))}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <ViewModeToggle viewMode={viewMode} onChange={changeViewMode} />
          {(syncConnections.length > 0 || (canSelect && tab === "reports")) && (
            <KebabMenu flip>
              {(close) => (
                <>
                  {syncConnections.map((connection) => (
                    <button key={connection.id} className="kebab-menu-item" onClick={() => { close(); setSyncing(connection); }}>
                      {syncConnections.length === 1 ? "Sincronizar" : `Sincronizar ${connection.name}`}
                    </button>
                  ))}
                  {canSelect && tab === "reports" && (
                    <button className="kebab-menu-item" onClick={() => { close(); setSelected(selected ? null : new Set()); }}>
                      {selected ? "Cancelar seleção" : "Selecionar"}
                    </button>
                  )}
                </>
              )}
            </KebabMenu>
          )}
        </div>
      </div>

      {loading ? (
        <SkeletonList count={4} />
      ) : (
        <>
          {tab === "reports" && (
            <div>
              <p style={{ color: "var(--color-text-muted)", fontSize: 14, margin: "0 0 16px" }}>
                Os relatórios que você pode abrir.
              </p>
              {reports.length === 0 ? (
                <p style={{ color: "var(--color-text-muted)" }}>Nenhum relatório disponível.</p>
              ) : (
                <ReportEntryList
                  entries={reports}
                  emptyMessage="Nenhum relatório disponível."
                  viewMode={viewMode}
                  onOpen={openReport}
                  renderMenu={renderMenu}
                  selection={selected ? { has: (key) => selected.has(key), toggle: toggleSelected } : undefined}
                />
              )}
            </div>
          )}

          {tab === "recommended" && (
            <ReportEntryList
              entries={full(recommended)}
              emptyMessage="Nenhuma recomendação no momento."
              viewMode={viewMode}
              onOpen={openReport}
              renderMenu={renderMenu}
            />
          )}

          {tab === "recent" && (
            <ReportEntryList
              entries={full(recent)}
              emptyMessage="Você ainda não abriu nenhum relatório."
              viewMode={viewMode}
              onOpen={openReport}
              renderMenu={renderMenu}
            />
          )}

          {tab === "favorites" && (
            <ReportEntryList
              entries={full(favoriteEntries)}
              emptyMessage="Você ainda não favoritou nenhum relatório."
              viewMode={viewMode}
              onOpen={openReport}
              renderMenu={renderMenu}
            />
          )}

          {tab === "shared" && (
            <div key={viewMode} className={`view-mode-fade ${viewMode === "icon" ? "settings-grid" : ""}`} style={viewMode === "list" ? { display: "flex", flexDirection: "column", gap: 8 } : undefined}>
              {shared.length === 0 ? (
                <p style={{ color: "var(--color-text-muted)", fontSize: 14 }}>Nenhum relatório foi compartilhado com você.</p>
              ) : (
                shared.map((report) => (
                  <button
                    key={report.id}
                    className="card home-collection-item"
                    onClick={() => openReport(report)}
                  >
                    <div style={{ flex: 1, minWidth: 0, textAlign: "left" }}>
                      <div style={{ fontWeight: 700 }}>{report.name}</div>
                      <div style={{ fontSize: 12, color: "var(--color-text-muted)" }}>Compartilhado com você</div>
                    </div>
                  </button>
                ))
              )}
            </div>
          )}
        </>
      )}

      {editingReport && (
        <NewReportForm
          key={editingReport.id}
          editingReport={editingReport}
          workspaceId={editingReport.collection_id}
          onCreated={() => {
            loadLists();
            showToast("Relatório atualizado.");
          }}
          onClose={() => setEditingReport(null)}
        />
      )}


      {thumbnailReport && (
        <ThumbnailPickerModal
          key={thumbnailReport.id}
          report={thumbnailReport}
          workspaceId={thumbnailReport.collection_id}
          onDone={() => {
            setThumbnailReport(null);
            loadLists();
            showToast("Miniatura atualizada.");
          }}
          onClose={() => setThumbnailReport(null)}
        />
      )}

      {accessEntry && (
        <HomeAccessPanel
          entry={accessEntry}
          sharedWith={accessEntry.dataset_id == null ? [] : reports.filter((r) => r.dataset_id === accessEntry.dataset_id && r.id !== accessEntry.id).map((r) => r.name)}
          onClose={() => setAccessEntry(null)}
          onChanged={reloadAll}
        />
      )}

      {tab === "reports" && selected && (
        <div className="rpt-bulk" role="region" aria-label="Ações em lote">
          <strong>{chosen.length} {chosen.length === 1 ? "selecionado" : "selecionados"}</strong>
          {canBulkShare && <button type="button" className="btn btn-secondary btn-sm" onClick={() => setShareItems(chosen)}>Compartilhar</button>}
          {canBulkFolders && <button type="button" className="btn btn-secondary btn-sm" onClick={() => setFolderItems(chosen)}>Coleções</button>}
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setSelected(null)}>Cancelar</button>
        </div>
      )}

      {/* Histórico e segurança abrem no lugar do Sobre; ao fechar, ele volta (já com os dados novos) */}
      {about && !security && !history && (
        <ItemAboutModal
          itemId={about.id}
          name={about.name}
          onClose={() => setAbout(null)}
          initialTab={aboutTab}
          onTabChange={setAboutTab}
          {...aboutActions(about)}
        />
      )}
      {security && <DatasetSecurityModal datasetId={security.id} datasetName={security.name} onClose={() => setSecurity(null)} onSaved={reloadAll} />}
      {history && <HistoryModal datasetId={history.id} name={history.name} onClose={() => setHistory(null)} />}
      {folderItems && <FoldersModal reports={folderItems} onClose={() => setFolderItems(null)} onDone={() => { setSelected(null); reloadAll(); }} />}
      {shareItems && <BulkShareModal items={shareItems} onClose={() => setShareItems(null)} onDone={() => { setSelected(null); reloadAll(); }} />}
      {syncing && (
        <CatalogSyncModal
          connection={{ id: syncing.id, name: syncing.name, tenant_id: "", client_id: "", client_secret_configured: true }}
          onClose={() => setSyncing(null)}
          onFinished={reloadAll}
        />
      )}

      {deletingEntry && (
        <ConfirmDialog
          title="Excluir relatório"
          message="Tem certeza que deseja excluir este relatório?"
          confirmLabel="Excluir"
          onConfirm={confirmDelete}
          onCancel={() => setDeletingEntry(null)}
        />
      )}
    </div>
  );
}
