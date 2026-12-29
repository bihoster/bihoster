import type { HomeReportEntry } from "../api/home";
import { useAccess } from "../context/AccessContext";
import KebabMenu from "./KebabMenu";
import MenuIcon from "./MenuIcon";

export type HomeReportAction = "about" | "favorite" | "thumbnail" | "edit" | "access" | "folders" | "delete";

/** Menu de tres pontinhos de um relatorio na tela inicial: as mesmas acoes do relatorio dentro da colecao, cada uma com a
 * permissao da colecao do relatorio, mais "Gerenciar acesso". O servidor confere de novo em cada rota. */
export default function HomeReportMenu({
  entry,
  isFavorite,
  onAction,
}: {
  entry: HomeReportEntry;
  isFavorite: boolean;
  onAction: (action: HomeReportAction, entry: HomeReportEntry) => void;
}) {
  const access = useAccess();
  const ws = entry.collection_id;
  const canEdit = access.canIn("relatorio.editar", ws);
  // A miniatura fica dentro de Editar; o item solto so sobra para quem gera miniatura mas nao edita
  const canThumbnail = !canEdit && access.canIn("relatorio.miniatura", ws);
  // Importado excluido volta na proxima sincronizacao: nao se oferece
  const canDelete = !entry.in_root && access.canIn("relatorio.excluir", ws);
  const canManageAccess = entry.can_share || access.can("permissoes.editar") || access.canInReport("relatorio.compartilhar", entry.id, ws);
  const canOpen = entry.can_open !== false;

  function item(action: HomeReportAction, icon: string, label: string, close: () => void, danger = false) {
    return (
      <button
        className={`kebab-menu-item kebab-menu-item-with-icon${danger ? " kebab-menu-item-danger" : ""}`}
        onClick={() => {
          close();
          onAction(action, entry);
        }}
      >
        <MenuIcon name={icon} />
        {label}
      </button>
    );
  }

  return (
    <KebabMenu flip>
      {(close) => (
        <>
          {item("about", "info", "Sobre", close)}
          {canOpen && item("favorite", isFavorite ? "star_half" : "star", isFavorite ? "Remover dos favoritos" : "Adicionar aos favoritos", close)}
          {canThumbnail && item("thumbnail", "image", "Atualizar miniatura", close)}
          {canEdit && item("edit", "edit", "Editar", close)}
          {canManageAccess && item("access", "lock_person", "Gerenciar acesso", close)}
          {entry.can_folders && item("folders", "folder_copy", "Coleções", close)}
          {canDelete && item("delete", "delete", "Excluir", close, true)}
        </>
      )}
    </KebabMenu>
  );
}
