import { useState } from "react";
import type { PanelKind } from "../../api/accessPanel";

export interface Level {
  name: string;
  text: string;
}

const LEVELS: Record<PanelKind, Level[]> = {
  report: [
    { name: "Ver", text: "Abre e lê o relatório. Não envia nem exporta." },
    { name: "Ver e exportar", text: "Além de ver, envia o relatório por e-mail e exporta (PDF, imagem, PowerPoint e Excel)." },
    {
      name: "Gerenciar",
      text: "Tudo isso, mais editar os dados do relatório, trocar a miniatura, atualizar os dados, ver o histórico de atualização, criar as próprias assinaturas e alertas e dar acesso a outras pessoas.",
    },
    { name: "Administrador", text: "Tudo do Gerenciar, mais as assinaturas e alertas de outras pessoas, excluir o relatório, a segurança por linha dos dados e o acesso ao modelo semântico. A parte do modelo vale para todos os relatórios que usam o mesmo modelo." },
    { name: "Personalizar", text: "Escolhe item por item, quando nenhum nível pronto serve." },
  ],
  dataset: [
    { name: "Ver", text: "Vê o modelo. Não dá acesso aos relatórios dele." },
    { name: "Ver e atualizar", text: "Além de ver, atualiza o modelo e consulta o histórico de atualizações." },
    { name: "Gerenciar", text: "Tudo isso, mais a segurança dos dados (RLS e OLS) e dar acesso a outras pessoas." },
    { name: "Personalizar", text: "Escolhe item por item, quando nenhum nível pronto serve." },
  ],
  connection: [
    { name: "Sincronizar", text: "Importa os relatórios e modelos desta conta do Power BI para o portal." },
  ],
  service: [
    { name: "Acessar", text: "Abre este serviço com o login do sistema. Não dá acesso aos outros serviços nem permite mudar o cadastro dele." },
  ],
};

/** Interrogacao discreta no topo do painel: ao passar o mouse, focar ou clicar explica cada nivel de permissao. */
export default function PermissionLevelsHelp({ kind, levels }: { kind?: PanelKind; levels?: Level[] }) {
  const list = levels ?? (kind ? LEVELS[kind] : []);
  const [pinned, setPinned] = useState(false);
  const [hover, setHover] = useState(false);
  const open = pinned || hover;

  return (
    <span className="rpt-help" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      <button
        type="button"
        className="rpt-help-trigger"
        aria-label="Entenda os níveis de permissão"
        aria-expanded={open}
        onClick={() => setPinned((p) => !p)}
        onBlur={() => setPinned(false)}
      >
        ?
      </button>
      {open && (
        <div className="rpt-help-pop" role="tooltip">
          <strong>Níveis de permissão</strong>
          <dl>
            {list.map((level) => (
              <div key={level.name}>
                <dt>{level.name}</dt>
                <dd>{level.text}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </span>
  );
}
