"""Testa a logica de permissao por grupos globais -- e a parte mais sensivel do sistema:
um bug aqui vaza (ou nega) acesso a colecoes inteiras. Cobre get_effective_role,
get_effective_roles_map e o bypass do grupo Administradores."""

from app.core.workspace_deps import (
    add_user_to_admin_group,
    ensure_user_in_default_group,
    get_effective_role,
    get_effective_roles_map,
    get_or_create_admin_group,
    get_or_create_default_group,
    is_platform_admin,
)
from app.models.user import UserRole
from app.core.access_roles import set_group_role


def test_usuario_sem_grupo_nenhum_nao_tem_acesso(db_session, make_user, make_workspace):
    user = make_user("solto@teste.com")
    workspace = make_workspace("Financeiro")

    assert get_effective_role(db_session, user.id, workspace.id) is None
    assert get_effective_roles_map(db_session, user.id) == {}


def test_admin_da_plataforma_tem_bypass_total_mesmo_sem_matriz(db_session, make_user, make_workspace):
    """Membro do grupo Administradores e admin em QUALQUER colecao, mesmo sem nenhuma
    permissao dada -- e o bypass documentado, nao um bug."""
    admin = make_user("admin@teste.com")
    workspace = make_workspace("RH")

    add_user_to_admin_group(db_session, admin.id)

    assert is_platform_admin(db_session, admin.id) is True
    assert get_effective_role(db_session, admin.id, workspace.id) == UserRole.admin
    assert get_effective_roles_map(db_session, admin.id) == {workspace.id: UserRole.admin}


def test_grupo_admin_bootstrap_e_idempotente(db_session):
    """Chamar get_or_create_admin_group/get_or_create_default_group varias vezes nao deve
    duplicar os grupos globais (backfill/bootstrap preguicoso usado em varios routers)."""
    g1 = get_or_create_admin_group(db_session)
    g2 = get_or_create_admin_group(db_session)
    d1 = get_or_create_default_group(db_session)
    d2 = get_or_create_default_group(db_session)

    assert g1.id == g2.id
    assert d1.id == d2.id


def test_permissao_gravada_na_colecao_nao_da_mais_nada(db_session, make_user, make_workspace):
    user = make_user("comum@teste.com")
    workspace = make_workspace("Financeiro")
    ensure_user_in_default_group(db_session, user.id)
    set_group_role(db_session, get_or_create_default_group(db_session).id, workspace.id, UserRole.admin)
    db_session.commit()

    assert get_effective_role(db_session, user.id, workspace.id) is None


def test_quem_ve_um_relatorio_enxerga_so_a_colecao_dele(db_session, make_user, make_workspace):
    from app.models.report import Report
    from app.models.report_grant import ReportGrant

    user = make_user("restrito@teste.com")
    dele, outra = make_workspace("Comercial"), make_workspace("Diretoria")
    report = Report(collection_id=dele.id, name="Vendas", pbi_workspace_id="w", pbi_report_id="r")
    db_session.add(report)
    db_session.commit()
    db_session.add(ReportGrant(report_id=report.id, user_id=user.id, permission_key="relatorio.ver"))
    db_session.commit()

    assert get_effective_roles_map(db_session, user.id) == {dele.id: UserRole.viewer}
    assert get_effective_role(db_session, user.id, outra.id) is None
