import type { HomeReportEntry } from "../api/home";
import type { KeyboardEvent, ReactNode } from "react";
import LazyMount from "./LazyMount";
import ReportThumbnail from "./ReportThumbnail";
import type { ViewMode } from "./ViewModeToggle";

/** Lista de relatorios da tela inicial (Relatorios, Recomendado, Recentes e Favoritos), em cartoes ou em linhas. */
export default function ReportEntryList({
  entries,
  emptyMessage,
  viewMode,
  onOpen,
  renderMenu,
}: {
  entries: HomeReportEntry[];
  emptyMessage: string;
  viewMode: ViewMode;
  onOpen: (entry: HomeReportEntry) => void;
  /** O conteudo do menu de tres pontinhos de cada relatorio (sem isso nao ha menu) */
  renderMenu?: (entry: HomeReportEntry) => ReactNode;
}) {
  // Menu de tres pontinhos, igual ao dos relatorios dentro das colecoes
  function menu(entry: HomeReportEntry) {
    if (!renderMenu) return null;
    return (
      <div style={{ display: "flex", alignItems: "center", flexShrink: 0, marginLeft: "auto" }} onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
        {renderMenu(entry)}
      </div>
    );
  }

  // Quem so ve o relatorio pelo catalogo nao o abre: o cartao fica sem clique e sem a miniatura, que abriria o relatorio
  const canOpen = (entry: HomeReportEntry) => entry.can_open !== false;

  function openProps(entry: HomeReportEntry) {
    if (!canOpen(entry)) return { title: "Você não tem acesso para abrir este relatório" };
    return {
      role: "button",
      tabIndex: 0,
      onClick: () => onOpen(entry),
      onKeyDown: (e: KeyboardEvent) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onOpen(entry);
        }
      },
    };
  }

  if (entries.length === 0) {
    return <p style={{ color: "var(--color-text-muted)", fontSize: 14 }}>{emptyMessage}</p>;
  }

  if (viewMode === "icon") {
    return (
      <div key="icon" className="report-icon-grid view-mode-fade" style={{ marginBottom: 20 }}>
        {entries.map((entry) => (
          <div
            key={entry.id}
            className="card report-icon-card"
            {...openProps(entry)}
          >
            <div className="report-icon-card-preview">
              {canOpen(entry) ? (
                <>
                  <LazyMount unmountWhenHidden placeholder={<div className="skeleton report-icon-card-preview-skeleton" />}>
                    <ReportThumbnail reportId={entry.id} thumbnailUrl={entry.thumbnail_url} />
                  </LazyMount>
                  <div className="report-icon-card-overlay">
                    <span className="material-symbols-outlined">fullscreen</span>
                  </div>
                </>
              ) : (
                <span className="material-symbols-outlined" style={{ display: "grid", placeItems: "center", height: "100%", color: "var(--color-text-muted)" }} aria-hidden="true">
                  lock
                </span>
              )}
            </div>
            <div className="report-icon-card-body" style={{ display: "flex", flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              <div style={{ minWidth: 0, flex: 1, textAlign: "left" }}>
                <div style={{ fontWeight: 600, fontSize: 14 }}>{entry.name}</div>
              </div>
              {menu(entry)}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div key="list" className="view-mode-fade" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {entries.map((entry) => (
        <div
          key={entry.id}
          className="card home-page-item"
          style={{ cursor: canOpen(entry) ? "pointer" : "default" }}
          {...openProps(entry)}
        >
          <span style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
            <span className="home-page-item-dot" />
            <span style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
              {entry.name}
            </span>
          </span>
          <span style={{ display: "flex", alignItems: "center", gap: 10, flexShrink: 0 }}>
            {renderMenu ? menu(entry) : <span className="home-page-item-arrow">&rsaquo;</span>}
          </span>
        </div>
      ))}
    </div>
  );
}
