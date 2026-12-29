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
  selection,
}: {
  entries: HomeReportEntry[];
  emptyMessage: string;
  viewMode: ViewMode;
  onOpen: (entry: HomeReportEntry) => void;
  /** O conteudo do menu de tres pontinhos de cada relatorio (sem isso nao ha menu) */
  renderMenu?: (entry: HomeReportEntry) => ReactNode;
  /** Modo de seleção: clicar num cartão marca ou desmarca */
  selection?: { has: (key: string) => boolean; toggle: (key: string) => void };
}) {
  // Menu de tres pontinhos, igual ao dos relatorios dentro das colecoes
  function menuBox(content: ReactNode) {
    return (
      <div style={{ display: "flex", alignItems: "center", flexShrink: 0, marginLeft: "auto" }} onClick={(e) => e.stopPropagation()} onKeyDown={(e) => e.stopPropagation()}>
        {content}
      </div>
    );
  }

  // Quem so ve o relatorio pelo catalogo nao o abre: o cartao fica sem clique e sem a miniatura, que abriria o relatorio
  const canOpen = (entry: HomeReportEntry) => entry.can_open !== false;

  const cards = entries.map((entry) => ({
    key: `report:${entry.id}`,
    name: entry.name,
    entry,
    open: canOpen(entry) ? () => onOpen(entry) : null,
    menu: renderMenu ? menuBox(renderMenu(entry)) : null,
  }));

  type Card = (typeof cards)[number];

  function openProps(card: Card) {
    const action = selection ? () => selection.toggle(card.key) : card.open;
    if (!action) return { title: "Você não tem acesso para abrir este relatório" };
    return {
      role: "button",
      tabIndex: 0,
      "aria-pressed": selection ? selection.has(card.key) : undefined,
      onClick: action,
      onKeyDown: (e: KeyboardEvent) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          action();
        }
      },
    };
  }

  const selectedStyle = (card: Card) => (selection?.has(card.key) ? { outline: "2px solid var(--color-primary-text)" } : undefined);

  const check = (card: Card) =>
    selection ? <input type="checkbox" aria-label={`Selecionar ${card.name}`} checked={selection.has(card.key)} readOnly tabIndex={-1} /> : null;

  const badges = (card: Card) => (
    <>
      {card.entry.pending && <span className="rpt-new">Novo</span>}
      {card.entry.missing && <span className="rpt-new" style={{ color: "#b91c1c", background: "#fee2e2" }}>Não encontrado</span>}
    </>
  );

  function placeholder(icon: string) {
    return (
      <span className="material-symbols-outlined" style={{ display: "grid", placeItems: "center", height: "100%", fontSize: 40, color: "var(--color-text-muted)" }} aria-hidden="true">
        {icon}
      </span>
    );
  }

  function preview(card: Card) {
    const entry = card.entry;
    if (!canOpen(entry)) return placeholder("lock");
    // Importado sem miniatura nao abre o relatorio ao vivo so para ilustrar: seriam dezenas de aberturas no Power BI
    if (entry.in_root && !entry.thumbnail_url) return placeholder("bar_chart");
    return (
      <>
        <LazyMount unmountWhenHidden placeholder={<div className="skeleton report-icon-card-preview-skeleton" />}>
          <ReportThumbnail reportId={entry.id} thumbnailUrl={entry.thumbnail_url} />
        </LazyMount>
        <div className="report-icon-card-overlay">
          <span className="material-symbols-outlined">fullscreen</span>
        </div>
      </>
    );
  }

  if (cards.length === 0) {
    return <p style={{ color: "var(--color-text-muted)", fontSize: 14 }}>{emptyMessage}</p>;
  }

  if (viewMode === "icon") {
    return (
      <div key="icon" className="report-icon-grid view-mode-fade" style={{ marginBottom: 20 }}>
        {cards.map((card) => (
          <div key={card.key} className="card report-icon-card" style={selectedStyle(card)} {...openProps(card)}>
            <div className="report-icon-card-preview">{preview(card)}</div>
            <div className="report-icon-card-body" style={{ display: "flex", flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
              {check(card)}
              <div style={{ minWidth: 0, flex: 1, textAlign: "left" }}>
                <div style={{ fontWeight: 600, fontSize: 14 }}>{card.name}</div>
              </div>
              {badges(card)}
              {!selection && card.menu}
            </div>
          </div>
        ))}
      </div>
    );
  }

  return (
    <div key="list" className="view-mode-fade" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {cards.map((card) => (
        <div key={card.key} className="card home-page-item" style={{ cursor: selection || card.open ? "pointer" : "default", ...selectedStyle(card) }} {...openProps(card)}>
          <span style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
            {check(card) ?? <span className="home-page-item-dot" />}
            <span style={{ fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{card.name}</span>
            {badges(card)}
          </span>
          <span style={{ display: "flex", alignItems: "center", gap: 10, flexShrink: 0 }}>
            {!selection && card.menu ? card.menu : <span className="home-page-item-arrow">&rsaquo;</span>}
          </span>
        </div>
      ))}
    </div>
  );
}
