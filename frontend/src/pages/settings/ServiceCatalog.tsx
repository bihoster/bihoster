import { useEffect, useState } from "react";
import * as servicesApi from "../../api/services";
import type { CatalogService } from "../../api/services";
import { extractErrorMessage } from "../../api/client";
import ConfirmDialog from "../../components/ConfirmDialog";
import { useToast } from "../../context/ToastContext";

/** Servicos que o sistema sabe instalar. Sem acesso ao Docker, mostra o comando para rodar no servidor. */
export default function ServiceCatalog({ onInstalled }: { onInstalled: () => void }) {
  const [items, setItems] = useState<CatalogService[]>([]);
  const [confirming, setConfirming] = useState<CatalogService | null>(null);
  const [showing, setShowing] = useState<string | null>(null);
  const { showToast } = useToast();
  const installing = items.some((item) => item.installing);

  const load = () => servicesApi.listCatalog().then(setItems);

  useEffect(() => {
    load().catch(() => showToast("Não foi possível carregar o que dá para instalar.", "error"));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Enquanto instala, pergunta de novo a cada 3 segundos
  useEffect(() => {
    if (!installing) return;
    const timer = setInterval(() => void load().catch(() => undefined), 3000);
    return () => clearInterval(timer);
  }, [installing]);

  async function install(item: CatalogService) {
    try {
      await servicesApi.installService(item.slug);
      await load();
      onInstalled();
      showToast("Instalação iniciada.");
    } catch (err: any) {
      showToast(extractErrorMessage(err) || "Não foi possível instalar.", "error");
    }
  }

  async function copy(command: string) {
    try {
      await navigator.clipboard.writeText(command);
      showToast("Comando copiado.");
    } catch {
      showToast("Não foi possível copiar. Selecione o texto e copie.", "error");
    }
  }

  if (!items.length) return null;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 20 }}>
      <h3 style={{ margin: 0 }}>Disponíveis para instalar</h3>
      {items.map((item) => (
        <div key={item.slug} className="card" style={{ padding: 14 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
            <div>
              <div style={{ fontWeight: 600, display: "flex", gap: 8, alignItems: "center" }}>
                <span className="material-symbols-outlined" style={{ fontSize: 20 }} aria-hidden="true">
                  {item.icon}
                </span>
                {item.name}
                {item.registered && <span style={{ fontSize: 12, fontWeight: 400, color: "var(--color-text-muted)" }}>(cadastrado)</span>}
              </div>
              <div style={{ fontSize: 12, color: "var(--color-text-muted)" }}>{item.description}</div>
              {item.version && (
                <div style={{ fontSize: 12, color: "var(--color-text-muted)", marginTop: 4 }}>
                  {item.update_available
                    ? `Instalada a ${item.installed_version}. Versão ${item.version} disponível.`
                    : item.installed_version
                      ? `Versão ${item.installed_version}, a mais nova.`
                      : `Última versão: ${item.version}.`}
                </div>
              )}
            </div>
            {item.can_install ? (
              <button type="button" className="btn btn-primary btn-sm" disabled={item.installing} onClick={() => setConfirming(item)}>
                {item.installing ? "Instalando..." : item.update_available ? "Atualizar" : item.registered ? "Instalar de novo" : "Instalar"}
              </button>
            ) : item.command ? (
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => setShowing(showing === item.slug ? null : item.slug)}>
                {showing === item.slug ? "Esconder comando" : "Ver comando"}
              </button>
            ) : null}
          </div>
          {!item.configured && (
            <p style={{ fontSize: 12, color: "var(--color-text-muted)", margin: "8px 0 0" }}>
              Ligue primeiro o portão de serviços (GATEWAY_SHARED_SECRET, GATEWAY_BASE_DOMAIN e GATEWAY_PORTAL_URL no .env).
            </p>
          )}
          {item.error && <p className="auth-error" role="alert">{item.error}</p>}
          {showing === item.slug && item.command && (
            <>
              <p style={{ fontSize: 12, color: "var(--color-text-muted)" }}>
                Rode no servidor. O texto leva a chave do serviço, então não o compartilhe. Depois cadastre o serviço com o endereço
                interno http://{item.slug}:8000.
              </p>
              <pre style={{ overflowX: "auto", fontSize: 12, padding: 10 }}>{item.command}</pre>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => void copy(item.command!)}>
                Copiar
              </button>
            </>
          )}
        </div>
      ))}
      {confirming && (
        <ConfirmDialog
          title={`${confirming.update_available ? "Atualizar" : "Instalar"} ${confirming.name}`}
          message="O servidor baixa a imagem e sobe o contêiner, sem porta publicada. O serviço é cadastrado; depois dê a permissão de acesso a quem deve usar."
          confirmLabel={confirming.update_available ? "Atualizar" : "Instalar"}
          onConfirm={() => {
            const item = confirming;
            setConfirming(null);
            void install(item);
          }}
          onCancel={() => setConfirming(null)}
        />
      )}
    </div>
  );
}
