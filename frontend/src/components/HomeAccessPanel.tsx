import type { HomeReportEntry } from "../api/home";
import PermissionsPanel from "./reports/PermissionsPanel";

/** "Gerenciar acesso" de um relatório do Início. É uma lista só: o nível de cada pessoa já diz o que ela pode nos
 * dados (modelo semântico). Quando outros relatórios usam o mesmo modelo, a janela avisa. */
export default function HomeAccessPanel({
  entry,
  sharedWith,
  onClose,
  onChanged,
}: {
  entry: HomeReportEntry;
  /** Outros relatórios que usam o mesmo modelo */
  sharedWith: string[];
  onClose: () => void;
  onChanged: () => void;
}) {
  return (
    <PermissionsPanel
      kind="report"
      itemId={entry.id}
      itemName={entry.name}
      onClose={onClose}
      onChanged={onChanged}
      dataFilterDatasetId={entry.can_security ? entry.dataset_id : null}
      note={
        sharedWith.length > 0 && (
          <p role="note" style={{ fontSize: 13, color: "var(--color-text-muted)", marginTop: 0 }}>
            Os níveis Gerenciar e Administrador alcançam os dados, usados também por: {sharedWith.join(", ")}.
          </p>
        )
      }
    />
  );
}
