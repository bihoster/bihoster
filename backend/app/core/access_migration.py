"""Copia os dados do modelo antigo para a tabela access_grants, uma unica vez.

Antes: cada grupo tinha um papel (viewer, editor ou admin) por colecao em GroupWorkspaceAccess, e
permissoes de funcionalidade em GroupPermission. Agora tudo vira linhas de access_grants. As tabelas
antigas ficam intactas ate a etapa de limpeza, para dar para voltar atras.

A permissao antiga "ia.gerenciar" era uma so e cobria varias areas; ao copiar, ela vira todos os itens novos
(chaves, modelos, bloqueios, registro e consumo), para ninguem perder acesso."""

import logging

from sqlalchemy.orm import Session

from app.core.access_catalog import (
    COLLECTION_VIEW,
    GLOBAL,
    LEGACY_EXPANSIONS,
    OWN_TO_OTHERS,
    PRESETS,
    REPORT_CAPABLE,
    REPORT_VIEW,
    scope_of,
    with_implied,
    with_implied_report,
)
from app.core.folder_tree import descendants, load_parent_map
from app.models.access_grant import AccessGrant, AccessInviteGrant, AccessMigrationMark, AccessMigrationStep
from app.models.group_permission import GroupPermission
from app.models.report import Report
from app.models.report_grant import ReportCollection, ReportGrant, ReportInviteGrant
from app.models.subscription import SubscriptionAccessMark
from app.models.user import UserRole
from app.models.workspace import GroupWorkspaceAccess

logger = logging.getLogger(__name__)

_ROLE_TO_PRESET = {
    UserRole.viewer: "leitor",
    UserRole.editor: "editor",
    UserRole.admin: "administrador",
}


def migrate_legacy_access(db: Session) -> int:
    """Devolve quantas linhas criou. Roda so uma vez: depois a marca impede de repetir."""
    if db.query(AccessMigrationMark).first():
        return 0

    created = 0
    for entry in db.query(GroupWorkspaceAccess).all():
        for key in with_implied(PRESETS[_ROLE_TO_PRESET[entry.role]]):
            db.add(AccessGrant(group_id=entry.group_id, workspace_id=entry.workspace_id, permission_key=key))
            created += 1

    # Uma permissao antiga pode virar varias novas; junta por grupo para nao repetir
    global_by_group: dict[int, set[str]] = {}
    for row in db.query(GroupPermission).all():
        for key in LEGACY_EXPANSIONS.get(row.permission_key, (row.permission_key,)):
            if scope_of(key) == GLOBAL:  # chave que nao existe mais no catalogo fica de fora
                global_by_group.setdefault(row.group_id, set()).add(key)
    for group_id, keys in global_by_group.items():
        for key in with_implied(keys):
            db.add(AccessGrant(group_id=group_id, workspace_id=None, permission_key=key))
            created += 1

    db.add(AccessMigrationMark())
    db.commit()
    logger.warning("Permissoes unificadas: %s linhas copiadas para access_grants", created)
    return created


OWN_SCOPE_STEP = "assinaturas-e-alertas-de-outras-pessoas"


def migrate_own_scope_split(db: Session) -> int:
    """Assinaturas e alertas passaram a ter permissoes separadas para o que a pessoa criou e para o que outras criaram.
    Antes, quem podia ver, editar, excluir ou enviar agora fazia isso em tudo da colecao. Para ninguem perder acesso,
    quem tinha cada permissao simples ganha a "-outras" equivalente, uma unica vez (a marca impede de repetir, senao
    reiniciar o servidor devolveria o que o administrador tirou depois). Vale para grupos, pessoas e convites pendentes.
    Devolve quantas linhas criou."""
    if db.get(AccessMigrationStep, OWN_SCOPE_STEP):
        return 0

    created = 0
    # So entra a permissao "-outras" equivalente a cada uma que ja tinham, e so se ainda nao tiverem; nada alem disso
    # (nem o que ela exige: quem tinha a simples ja tinha ver a colecao e as outras exigencias)
    held = {(row.group_id, row.user_id, row.workspace_id, row.permission_key) for row in db.query(AccessGrant).all()}
    wanted: dict[tuple, set[str]] = {}
    for row in db.query(AccessGrant).filter(AccessGrant.permission_key.in_(list(OWN_TO_OTHERS))).all():
        wanted.setdefault((row.group_id, row.user_id, row.workspace_id), set()).add(OWN_TO_OTHERS[row.permission_key])
    for (group_id, user_id, workspace_id), keys in wanted.items():
        for key in sorted(keys):
            if (group_id, user_id, workspace_id, key) in held:
                continue
            db.add(AccessGrant(group_id=group_id, user_id=user_id, workspace_id=workspace_id, permission_key=key))
            created += 1

    # Permissoes reservadas para quem ainda vai se cadastrar
    invite_existing = {
        (row.email, row.workspace_id, row.permission_key)
        for row in db.query(AccessInviteGrant).filter(AccessInviteGrant.permission_key.in_(list(OWN_TO_OTHERS.values()))).all()
    }
    for row in db.query(AccessInviteGrant).filter(AccessInviteGrant.permission_key.in_(list(OWN_TO_OTHERS))).all():
        key = OWN_TO_OTHERS[row.permission_key]
        if (row.email, row.workspace_id, key) not in invite_existing:
            invite_existing.add((row.email, row.workspace_id, key))
            db.add(AccessInviteGrant(email=row.email, workspace_id=row.workspace_id, permission_key=key))
            created += 1

    db.add(AccessMigrationStep(name=OWN_SCOPE_STEP))
    db.commit()
    logger.warning("Permissoes de assinaturas e alertas de outras pessoas: %s linhas criadas", created)
    return created


COLLECTION_TO_REPORTS_STEP = "colecao-so-organiza"


def migrate_collection_access_to_reports(db: Session) -> int:
    """A colecao passou a so organizar: o acesso fica no relatorio. Para ninguem perder nada, o que um grupo, uma pessoa
    ou um convite tinha numa colecao e copiado, item por item, para cada relatorio que aparece nela ou nas de dentro dela
    (inclusive os que aparecem por vinculo). "Ver a colecao" vira "ver o relatorio"; o que e da colecao em si (publicar,
    renomear, excluir...) nao e copiado. As linhas antigas ficam intactas, para dar para voltar atras. Roda uma unica
    vez: depois, relatorio novo numa colecao nao herda nada. Devolve quantas linhas criou."""
    if db.get(AccessMigrationStep, COLLECTION_TO_REPORTS_STEP):
        return 0

    parents = load_parent_map(db)
    reports_in: dict[int, set[int]] = {}
    for report_id, collection_id in db.query(Report.id, Report.collection_id).all():
        reports_in.setdefault(collection_id, set()).add(report_id)
    for report_id, collection_id in db.query(ReportCollection.report_id, ReportCollection.collection_id).all():
        reports_in.setdefault(collection_id, set()).add(report_id)

    def reports_under(workspace_id: int) -> set[int]:
        found: set[int] = set()
        for folder in {workspace_id, *descendants(parents, workspace_id)}:
            found |= reports_in.get(folder, set())
        return found

    def report_key(key: str) -> str | None:
        if key == COLLECTION_VIEW:
            return REPORT_VIEW
        return key if key in REPORT_CAPABLE else None

    wanted: dict[tuple, set[str]] = {}
    for row in db.query(AccessGrant).filter(AccessGrant.workspace_id.isnot(None)).all():
        key = report_key(row.permission_key)
        if key is None:
            continue
        for report_id in reports_under(row.workspace_id):
            wanted.setdefault((report_id, row.group_id, row.user_id), set()).add(key)
    # Quem ja via pela coleção continua vendo mesmo que a assinatura que tambem deu o "ver" acabe
    for (report_id, _, user_id), keys in wanted.items():
        if user_id is not None and REPORT_VIEW in with_implied_report(keys):
            db.query(SubscriptionAccessMark).filter(
                SubscriptionAccessMark.report_id == report_id, SubscriptionAccessMark.user_id == user_id
            ).delete(synchronize_session=False)
    held = {(g.report_id, g.group_id, g.user_id, g.permission_key) for g in db.query(ReportGrant).all()}
    created = 0
    for (report_id, group_id, user_id), keys in wanted.items():
        for key in with_implied_report(keys):
            if (report_id, group_id, user_id, key) in held:
                continue
            db.add(ReportGrant(report_id=report_id, group_id=group_id, user_id=user_id, permission_key=key))
            created += 1

    # Permissoes reservadas para quem ainda vai se cadastrar
    invited: dict[tuple, set[str]] = {}
    for row in db.query(AccessInviteGrant).filter(AccessInviteGrant.workspace_id.isnot(None)).all():
        key = report_key(row.permission_key)
        if key is None:
            continue
        for report_id in reports_under(row.workspace_id):
            invited.setdefault((row.email, report_id), set()).add(key)
    held_invites = {(g.email, g.report_id, g.permission_key) for g in db.query(ReportInviteGrant).all()}
    for (email, report_id), keys in invited.items():
        for key in with_implied_report(keys):
            if (email, report_id, key) in held_invites:
                continue
            db.add(ReportInviteGrant(email=email, report_id=report_id, permission_key=key))
            created += 1

    db.add(AccessMigrationStep(name=COLLECTION_TO_REPORTS_STEP))
    db.commit()
    logger.warning("Acesso das colecoes copiado para os relatorios: %s linhas criadas", created)
    return created
