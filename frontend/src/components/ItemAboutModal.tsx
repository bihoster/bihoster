import { useEffect, useState } from "react";
import { extractErrorMessage } from "../api/client";
import * as homeApi from "../api/home";
import type { AboutItem } from "../api/home";
import { formatDateTime } from "../utils/datetime";
import Modal from "./Modal";
import { AvatarStack } from "./reports/Avatar";

const STATUS: Record<string, string> = { Completed: "concluída", Failed: "falhou", Unknown: "em andamento", Disabled: "desativada" };

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "150px minmax(0, 1fr)", gap: 10, fontSize: 14 }}>
      <dt style={{ color: "var(--color-text-muted)" }}>{label}</dt>
      <dd style={{ margin: 0, overflowWrap: "anywhere" }}>{children}</dd>
    </div>
  );
}

function rlsText(item: AboutItem["item"]): string {
  const { requires_identity, role_grants } = item.rls;
  if (role_grants > 0) return `${role_grants} ${role_grants === 1 ? "função" : "funções"}`;
  if (requires_identity == null) return "—";
  return requires_identity ? "Por usuário" : "Não";
}

const TABS = [
  { key: "general", label: "Geral" },
  { key: "refresh", label: "Atualização" },
  { key: "security", label: "Segurança" },
] as const;

export type AboutTab = (typeof TABS)[number]["key"];

const LIST = { display: "flex", flexDirection: "column", gap: 10, margin: 0 } as const;
const ACTIONS = { display: "flex", flexWrap: "wrap", gap: 8, marginTop: 16 } as const;

/** Janela "Sobre" de um relatório: as informações e o que se faz com os dados dele. A última e a próxima
 * atualização são consultadas no Power BI ao abrir. Cada botão só vem para quem pode usá-lo. */
export default function ItemAboutModal({
  itemId,
  name,
  onClose,
  onRefresh,
  onHistory,
  onSecurity,
  initialTab = "general",
  onTabChange,
}: {
  itemId: number;
  name: string;
  onClose: () => void;
  onRefresh?: () => void;
  onHistory?: () => void;
  onSecurity?: () => void;
  /** A aba aberta; quem chama a guarda para voltar nela depois do histórico ou da segurança */
  initialTab?: AboutTab;
  onTabChange?: (tab: AboutTab) => void;
}) {
  const [tab, setTab] = useState<AboutTab>(initialTab);
  const [about, setAbout] = useState<AboutItem | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    homeApi
      .getAbout(itemId)
      .then((data) => !cancelled && setAbout(data))
      .catch((err) => !cancelled && setError(extractErrorMessage(err) || "Não foi possível ler os dados."));
    return () => {
      cancelled = true;
    };
  }, [itemId]);

  const item = about?.item;
  const status = about?.last_refresh_status;

  return (
    <Modal title={`Sobre ${name}`} onClose={onClose}>
      {error && <p className="auth-error" role="alert">{error}</p>}
      {!about && !error && <div className="rpt-skel" aria-label="Carregando" aria-busy="true" />}
      {about && item && (
        <>
          <div className="settings-tabs" role="tablist" style={{ marginBottom: 16 }}>
            {TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={tab === t.key}
                className={`settings-tab ${tab === t.key ? "settings-tab-active" : ""}`}
                onClick={() => {
                  setTab(t.key);
                  onTabChange?.(t.key);
                }}
              >
                {t.label}
              </button>
            ))}
          </div>

          {tab === "general" && (
            <dl style={LIST}>
              <Row label="Workspace">{item.pbi_workspace_name}</Row>
              {about.connection_name && <Row label="Conta do Power BI">{about.connection_name}</Row>}
              <Row label="Coleções">{item.folders.length > 0 ? item.folders.join(", ") : "Nenhuma (só no catálogo)"}</Row>
              <Row label="Modelo semântico">{item.dataset_name ?? "—"}</Row>
              {item.missing && <Row label="Aviso">Não foi encontrado no Power BI na última sincronização.</Row>}
            </dl>
          )}

          {tab === "refresh" && (
            <>
              <dl style={LIST}>
                <Row label="Última atualização">
                  {about.last_refresh_at ? formatDateTime(about.last_refresh_at) : "—"}
                  {status ? ` (última tentativa: ${STATUS[status] ?? status})` : ""}
                </Row>
                <Row label="Próxima atualização">{about.next_refresh_at ? formatDateTime(about.next_refresh_at) : "—"}</Row>
              </dl>
              {(onRefresh || onHistory) && (
                <div style={ACTIONS}>
                  {onRefresh && <button type="button" className="btn btn-secondary btn-sm" onClick={onRefresh}>Atualizar agora</button>}
                  {onHistory && <button type="button" className="btn btn-ghost btn-sm" onClick={onHistory}>Histórico de atualização</button>}
                </div>
              )}
            </>
          )}

          {tab === "security" && (
            <>
              <dl style={LIST}>
                <Row label="Segurança por linha">{rlsText(item)}</Row>
                {about.show_access && (
                  <Row label="Acesso direto">
                    {item.access.count > 0 ? <AvatarStack people={item.access.people} count={item.access.count} /> : "Ninguém recebeu acesso direto"}
                  </Row>
                )}
              </dl>
              {onSecurity && (
                <div style={ACTIONS}>
                  <button type="button" className="btn btn-secondary btn-sm" onClick={onSecurity}>Configurar segurança</button>
                </div>
              )}
            </>
          )}
        </>
      )}
    </Modal>
  );
}
