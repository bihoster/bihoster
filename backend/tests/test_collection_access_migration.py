"""Conversao do acesso das colecoes para os relatorios (a colecao passou a so organizar)."""

from app.core.access_migration import migrate_collection_access_to_reports
from app.models.access_grant import AccessGrant, AccessInviteGrant
from app.models.report import Report
from app.models.report_grant import ReportCollection, ReportGrant, ReportInviteGrant
from app.models.workspace import Group


def _cenario(db, make_workspace, make_user):
    pai, filha, outra = make_workspace("Comercial"), make_workspace("Vendas"), make_workspace("Outra")
    filha.parent_id = pai.id
    pbi = {"pbi_workspace_id": "ws", "pbi_report_id": "rel"}
    reports = [Report(collection_id=pai.id, name="No pai", **pbi), Report(collection_id=filha.id, name="Na filha", **pbi),
               Report(collection_id=outra.id, name="Vinculado", **pbi), Report(collection_id=outra.id, name="Fora", **pbi)]
    db.add_all(reports)
    group = Group(name="Time")
    db.add(group)
    db.commit()
    db.add(ReportCollection(report_id=reports[2].id, collection_id=pai.id))
    db.commit()
    return pai, reports, group, make_user("ana@example.com")


def _de(db, **subject):
    found: dict[str, set[str]] = {}
    for grant in db.query(ReportGrant).filter_by(**subject).all():
        name = db.get(Report, grant.report_id).name
        found.setdefault(name, set()).add(grant.permission_key)
    return found


def test_copia_para_os_relatorios_da_colecao_e_das_de_dentro(db_session, make_workspace, make_user):
    pai, _, group, ana = _cenario(db_session, make_workspace, make_user)
    for key in ("colecao.ver", "relatorio.exportar", "relatorio.publicar", "colecao.editar"):
        db_session.add(AccessGrant(group_id=group.id, workspace_id=pai.id, permission_key=key))
    db_session.add(AccessGrant(user_id=ana.id, workspace_id=pai.id, permission_key="assinatura.criar"))
    db_session.commit()

    migrate_collection_access_to_reports(db_session)

    ver = {"relatorio.ver", "relatorio.exportar"}
    assert _de(db_session, group_id=group.id) == {"No pai": ver, "Na filha": ver, "Vinculado": ver}
    # So o que vale num relatorio, com o que ele exige
    assert _de(db_session, user_id=ana.id)["Na filha"] == {"relatorio.ver", "assinatura.ver", "assinatura.criar"}
    # O antigo continua la
    assert db_session.query(AccessGrant).count() == 5


def test_convite_pendente_e_convertido(db_session, make_workspace, make_user):
    pai, reports, _, _ = _cenario(db_session, make_workspace, make_user)
    db_session.add(AccessInviteGrant(email="novo@example.com", workspace_id=pai.id, permission_key="colecao.ver"))
    db_session.commit()

    migrate_collection_access_to_reports(db_session)

    found = {row.report_id for row in db_session.query(ReportInviteGrant).all()}
    assert found == {reports[0].id, reports[1].id, reports[2].id}


def test_roda_uma_vez_so_e_nao_repete_o_que_ja_existe(db_session, make_workspace, make_user):
    pai, reports, group, _ = _cenario(db_session, make_workspace, make_user)
    db_session.add(AccessGrant(group_id=group.id, workspace_id=pai.id, permission_key="colecao.ver"))
    db_session.add(ReportGrant(report_id=reports[0].id, group_id=group.id, permission_key="relatorio.ver"))
    db_session.commit()

    assert migrate_collection_access_to_reports(db_session) == 2
    db_session.query(ReportGrant).delete()
    db_session.commit()
    assert migrate_collection_access_to_reports(db_session) == 0


def test_quem_so_organiza_cadastra_mas_nao_ganha_acesso_ao_conteudo(client, db_session):
    def entrar(email):
        client.post("/auth/register", json={"name": "Pessoa", "email": email, "password": "SenhaForte123"})
        token = client.post("/auth/login", json={"email": email, "password": "SenhaForte123"}).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    admin, bia = entrar("admin@example.com"), entrar("bia@example.com")
    bia_id = client.get("/auth/me", headers=bia).json()["id"]
    colecao = client.post("/workspaces/", json={"name": "Vendas"}, headers=admin).json()["id"]
    conta = client.post("/powerbi-connections/", json={"name": "Conta", "tenant_id": "t", "client_id": "c", "client_secret": "s"}, headers=admin).json()["id"]
    client.put(f"/access/users/{bia_id}", json={"blocks": [{"workspace_id": None, "permissions": ["colecao.organizar"]}]}, headers=admin)

    criado = client.post(
        f"/workspaces/{colecao}/reports/",
        json={"name": "Novo", "powerbi_connection_id": conta, "pbi_workspace_id": "w", "pbi_report_id": "r"},
        headers=bia,
    )

    assert criado.status_code == 201, criado.text
    assert db_session.query(ReportGrant).filter_by(user_id=bia_id).count() == 0
    assert client.get(f"/workspaces/{colecao}/powerbi/reports/{criado.json()['id']}/embed", headers=bia).status_code == 403
    movido = client.post(f"/workspaces/{colecao}/reports/{criado.json()['id']}/move", json={"direction": "up"}, headers=bia)
    assert movido.status_code == 200 and movido.json() == []


def test_quem_entra_num_grupo_nao_pode_ganhar_relatorio_que_quem_adiciona_nao_ve(client):
    def entrar(email):
        client.post("/auth/register", json={"name": "Pessoa", "email": email, "password": "SenhaForte123"})
        token = client.post("/auth/login", json={"email": email, "password": "SenhaForte123"}).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    admin, bia = entrar("admin@example.com"), entrar("bia@example.com")
    bia_id = client.get("/auth/me", headers=bia).json()["id"]
    colecao = client.post("/workspaces/", json={"name": "Vendas"}, headers=admin).json()["id"]
    conta = client.post("/powerbi-connections/", json={"name": "Conta", "tenant_id": "t", "client_id": "c", "client_secret": "s"}, headers=admin).json()["id"]
    report = client.post(
        f"/workspaces/{colecao}/reports/",
        json={"name": "Folha", "powerbi_connection_id": conta, "pbi_workspace_id": "w", "pbi_report_id": "r"},
        headers=admin,
    ).json()["id"]
    grupo = client.post("/groups/", json={"name": "Diretoria"}, headers=admin).json()["id"]
    client.put(f"/access-panel/report/{report}/group/{grupo}", json={"preset": "ver"}, headers=admin)
    client.put(f"/access/users/{bia_id}", json={"blocks": [{"workspace_id": None, "permissions": ["grupos.participantes"]}]}, headers=admin)

    resposta = client.post(f"/groups/{grupo}/members", json={"email": "bia@example.com"}, headers=bia)

    assert resposta.status_code == 403, resposta.text
