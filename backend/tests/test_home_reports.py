"""Relatorios da tela inicial: todos, recentes e recomendados. O acesso vem sempre do relatorio."""

from datetime import datetime, timedelta, timezone

from app.core.root_collection import ensure_root_collection
from app.models.access_grant import AccessGrant
from app.models.audit_log import AuditLog
from app.models.report import Report
from tests.access_helpers import grupo_padrao_id


def _register_and_login(client, email: str = "admin@example.com") -> tuple[dict, int]:
    client.post("/auth/register", json={"name": email.split("@")[0], "email": email, "password": "SenhaForte123"})
    token = client.post("/auth/login", json={"email": email, "password": "SenhaForte123"}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    return headers, client.get("/auth/me", headers=headers).json()["id"]


def _connection(client, headers) -> dict:
    return client.post(
        "/powerbi-connections/",
        json={"name": "Conta", "tenant_id": "t1", "client_id": "c1", "client_secret": "s1"},
        headers=headers,
    ).json()


def _workspace(client, headers, name: str) -> dict:
    return client.post("/workspaces/", json={"name": name}, headers=headers).json()


def _report(client, headers, workspace: dict, connection: dict, name: str) -> dict:
    resp = client.post(
        f"/workspaces/{workspace['id']}/reports/",
        json={
            "name": name,
            "powerbi_connection_id": connection["id"],
            "pbi_workspace_id": "pbi-ws-1",
            "pbi_report_id": f"pbi-{name}",
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    _todos_veem(client, headers, resp.json()["id"])
    return resp.json()


def _todos_veem(client, headers, report_id: int, permissoes=("relatorio.ver",)):
    url = f"/access-panel/report/{report_id}/group/{grupo_padrao_id(client, headers)}"
    assert client.put(url, json={"permissions": list(permissoes)}, headers=headers).status_code == 200


def _utc_naive(minutes_ago: int) -> datetime:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).replace(tzinfo=None)


def _view(db_session, user_id: int, report: dict, minutes_ago: int):
    db_session.add(
        AuditLog(
            user_id=user_id,
            workspace_id=report["collection_id"],
            action="view_report",
            entity="report",
            entity_id=str(report["id"]),
            created_at=_utc_naive(minutes_ago),
        )
    )


def _tirar_acesso_do_grupo_padrao(client, admin, workspace: dict):
    for report in client.get(f"/workspaces/{workspace['id']}/reports/", headers=admin).json():
        _todos_veem(client, admin, report["id"], ())


def test_lista_os_relatorios_das_colecoes_que_a_pessoa_ve_em_ordem_de_nome(client):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    comercial = _workspace(client, admin, "Comercial")
    financeiro = _workspace(client, admin, "Financeiro")
    _report(client, admin, comercial, connection, "Vendas")
    _report(client, admin, financeiro, connection, "Caixa")

    resp = client.get("/home/reports", headers=admin)

    assert resp.status_code == 200
    assert [(r["name"], r["collection_name"]) for r in resp.json()] == [("Caixa", "Financeiro"), ("Vendas", "Comercial")]


def test_relatorio_de_colecao_sem_acesso_nao_aparece(client):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    secreta = _workspace(client, admin, "Diretoria")
    aberta = _workspace(client, admin, "Comercial")
    _report(client, admin, secreta, connection, "Folha")
    _report(client, admin, aberta, connection, "Vendas")
    _tirar_acesso_do_grupo_padrao(client, admin, secreta)
    outro, _ = _register_and_login(client, "outro@example.com")

    assert [r["name"] for r in client.get("/home/reports", headers=outro).json()] == ["Vendas"]
    assert {r["name"] for r in client.get("/home/reports", headers=admin).json()} == {"Folha", "Vendas"}


def test_relatorio_em_duas_pastas_aparece_uma_vez(client):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    a = _workspace(client, admin, "A")
    b = _workspace(client, admin, "B")
    report = _report(client, admin, a, connection, "Vendas")
    resp = client.put(
        f"/workspaces/{a['id']}/reports/{report['id']}/folders",
        json={"collection_ids": [a["id"], b["id"]]},
        headers=admin,
    )
    assert resp.status_code == 200, resp.text

    reports = client.get("/home/reports", headers=admin).json()

    assert [r["name"] for r in reports] == ["Vendas"]


def test_sem_login_e_negado(client):
    for rota in ("reports", "recent", "recommended"):
        assert client.get(f"/home/{rota}").status_code == 401


def test_recentes_ordena_pela_abertura_mais_recente_e_nao_repete_relatorio(client, db_session):
    admin, user_id = _register_and_login(client)
    connection = _connection(client, admin)
    ws = _workspace(client, admin, "Comercial")
    a = _report(client, admin, ws, connection, "A")
    b = _report(client, admin, ws, connection, "B")
    _report(client, admin, ws, connection, "C")

    # a aberto ha muito tempo e ha pouco, b no meio, c nunca
    _view(db_session, user_id, a, 500)
    _view(db_session, user_id, b, 100)
    _view(db_session, user_id, a, 5)
    db_session.commit()

    resp = client.get("/home/recent", headers=admin)

    assert [r["id"] for r in resp.json()] == [a["id"], b["id"]]


def test_recentes_nao_degrada_quando_um_relatorio_e_aberto_muitas_vezes(client, db_session):
    admin, user_id = _register_and_login(client)
    connection = _connection(client, admin)
    ws = _workspace(client, admin, "Comercial")
    a, b, c = (_report(client, admin, ws, connection, nome) for nome in "ABC")

    _view(db_session, user_id, b, 300)
    _view(db_session, user_id, c, 200)
    for i in range(60):
        _view(db_session, user_id, a, 100 - i // 2)
    db_session.commit()

    resp = client.get("/home/recent", headers=admin)

    assert [r["id"] for r in resp.json()] == [a["id"], c["id"], b["id"]]


def test_recentes_so_mostra_as_aberturas_da_propria_pessoa(client, db_session):
    admin, admin_id = _register_and_login(client)
    connection = _connection(client, admin)
    ws = _workspace(client, admin, "Comercial")
    a = _report(client, admin, ws, connection, "A")
    outro, _ = _register_and_login(client, "outro@example.com")
    _view(db_session, admin_id, a, 5)
    db_session.commit()

    assert client.get("/home/recent", headers=outro).json() == []


def test_recentes_descarta_relatorio_que_a_pessoa_perdeu_o_acesso(client, db_session):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    ws = _workspace(client, admin, "Diretoria")
    report = _report(client, admin, ws, connection, "Folha")
    outro, outro_id = _register_and_login(client, "outro@example.com")
    _view(db_session, outro_id, report, 5)
    db_session.commit()
    assert [r["id"] for r in client.get("/home/recent", headers=outro).json()] == [report["id"]]

    _tirar_acesso_do_grupo_padrao(client, admin, ws)

    assert client.get("/home/recent", headers=outro).json() == []


def test_recomendado_poe_os_mais_abertos_primeiro_e_completa_com_os_mais_novos(client, db_session):
    admin, admin_id = _register_and_login(client)
    _, outro_id = _register_and_login(client, "outro@example.com")
    connection = _connection(client, admin)
    ws = _workspace(client, admin, "Comercial")
    a, b, c = (_report(client, admin, ws, connection, nome) for nome in "ABC")

    # b: 3 aberturas, a: 1 abertura, c: nenhuma
    _view(db_session, admin_id, b, 10)
    _view(db_session, outro_id, b, 20)
    _view(db_session, outro_id, b, 30)
    _view(db_session, admin_id, a, 15)
    db_session.commit()

    resp = client.get("/home/recommended", headers=admin)

    assert [r["id"] for r in resp.json()] == [b["id"], a["id"], c["id"]]


def test_recomendado_ignora_aberturas_com_mais_de_30_dias(client, db_session):
    admin, admin_id = _register_and_login(client)
    connection = _connection(client, admin)
    ws = _workspace(client, admin, "Comercial")
    a = _report(client, admin, ws, connection, "A")
    b = _report(client, admin, ws, connection, "B")
    # a foi muito aberto, mas ha 40 dias; b uma vez agora
    for _ in range(5):
        _view(db_session, admin_id, a, 40 * 24 * 60)
    _view(db_session, admin_id, b, 10)
    db_session.commit()

    resp = client.get("/home/recommended", headers=admin)

    assert [r["id"] for r in resp.json()] == [b["id"], a["id"]]


def test_recomendado_sem_historico_mostra_os_mais_novos_e_respeita_o_limite(client):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    ws = _workspace(client, admin, "Comercial")
    criados = [_report(client, admin, ws, connection, f"R{i:02d}") for i in range(15)]

    resp = client.get("/home/recommended", headers=admin)

    assert [r["id"] for r in resp.json()] == [r["id"] for r in reversed(criados)][:12]


def test_recomendado_nao_traz_relatorio_sem_acesso(client, db_session):
    admin, admin_id = _register_and_login(client)
    connection = _connection(client, admin)
    secreta = _workspace(client, admin, "Diretoria")
    folha = _report(client, admin, secreta, connection, "Folha")
    for _ in range(3):
        _view(db_session, admin_id, folha, 10)
    db_session.commit()
    _tirar_acesso_do_grupo_padrao(client, admin, secreta)
    outro, _ = _register_and_login(client, "outro@example.com")

    assert client.get("/home/recommended", headers=outro).json() == []


def _same_powerbi_report(client, headers, workspace: dict, connection: dict, name: str, pbi_report: str = "pbi-carteira") -> dict:
    """Cadastra em uma colecao o MESMO relatorio do Power BI (mesmos ids) que ja pode estar em outras."""
    resp = client.post(
        f"/workspaces/{workspace['id']}/reports/",
        json={
            "name": name,
            "powerbi_connection_id": connection["id"],
            "pbi_workspace_id": "pbi-ws-1",
            "pbi_report_id": pbi_report,
        },
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    _todos_veem(client, headers, resp.json()["id"])
    return resp.json()


def _tres_colecoes_com_o_mesmo_relatorio(client, admin):
    connection = _connection(client, admin)
    diretoria = _workspace(client, admin, "Diretoria")
    comercial = _workspace(client, admin, "Comercial")
    credenciamento = _workspace(client, admin, "Credenciamento")
    return [_same_powerbi_report(client, admin, w, connection, "Carteira") for w in (diretoria, comercial, credenciamento)]


def test_mesmo_relatorio_do_power_bi_em_varias_colecoes_aparece_uma_vez(client):
    admin, _ = _register_and_login(client)
    cadastros = _tres_colecoes_com_o_mesmo_relatorio(client, admin)

    reports = client.get("/home/reports", headers=admin).json()

    assert [r["name"] for r in reports] == ["Carteira"]
    # Sem favorito, quem representa e o cadastro mais antigo
    assert reports[0]["id"] == min(c["id"] for c in cadastros)


def test_relatorios_diferentes_com_o_mesmo_nome_continuam_separados(client):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    a = _workspace(client, admin, "A")
    b = _workspace(client, admin, "B")
    _same_powerbi_report(client, admin, a, connection, "Custo", pbi_report="pbi-custo-1")
    _same_powerbi_report(client, admin, b, connection, "Custo", pbi_report="pbi-custo-2")

    assert [r["name"] for r in client.get("/home/reports", headers=admin).json()] == ["Custo", "Custo"]


def test_quem_representa_o_relatorio_e_o_cadastro_favoritado(client):
    admin, _ = _register_and_login(client)
    cadastros = _tres_colecoes_com_o_mesmo_relatorio(client, admin)
    favorito = max(c["id"] for c in cadastros)
    assert client.post(f"/favorites/{favorito}", headers=admin).status_code == 201

    reports = client.get("/home/reports", headers=admin).json()

    assert [r["id"] for r in reports] == [favorito]


def test_so_conta_o_cadastro_que_a_pessoa_acessa(client):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    secreta = _workspace(client, admin, "Diretoria")
    aberta = _workspace(client, admin, "Comercial")
    _same_powerbi_report(client, admin, secreta, connection, "Carteira")
    visivel = _same_powerbi_report(client, admin, aberta, connection, "Carteira")
    _tirar_acesso_do_grupo_padrao(client, admin, secreta)
    outro, _ = _register_and_login(client, "outro@example.com")

    reports = client.get("/home/reports", headers=outro).json()

    # A pessoa sem acesso a Diretoria ve o cadastro da Comercial, nunca o da outra colecao
    assert [(r["id"], r["collection_name"]) for r in reports] == [(visivel["id"], "Comercial")]


def test_recentes_une_as_aberturas_do_mesmo_relatorio_em_varias_colecoes(client, db_session):
    admin, user_id = _register_and_login(client)
    cadastros = _tres_colecoes_com_o_mesmo_relatorio(client, admin)
    outro = _same_powerbi_report(client, admin, _workspace(client, admin, "Outra"), _connection(client, admin), "Caixa", "pbi-caixa")
    _view(db_session, user_id, cadastros[0], minutes_ago=30)
    _view(db_session, user_id, cadastros[2], minutes_ago=5)
    _view(db_session, user_id, outro, minutes_ago=10)
    db_session.commit()

    recent = client.get("/home/recent", headers=admin).json()

    assert [r["name"] for r in recent] == ["Carteira", "Caixa"]


def test_recomendado_soma_as_aberturas_do_mesmo_relatorio_em_varias_colecoes(client, db_session):
    admin, user_id = _register_and_login(client)
    cadastros = _tres_colecoes_com_o_mesmo_relatorio(client, admin)
    outro = _same_powerbi_report(client, admin, _workspace(client, admin, "Outra"), _connection(client, admin), "Caixa", "pbi-caixa")
    # Cada cadastro de Carteira teve 1 abertura (3 no total); Caixa teve 2
    for cadastro in cadastros:
        _view(db_session, user_id, cadastro, minutes_ago=10)
    _view(db_session, user_id, outro, minutes_ago=10)
    _view(db_session, user_id, outro, minutes_ago=20)
    db_session.commit()

    recommended = client.get("/home/recommended", headers=admin).json()

    assert [r["name"] for r in recommended] == ["Carteira", "Caixa"]


def _imported_report(db_session, connection: dict, name: str, pbi_report: str, dataset: str | None = None) -> int:
    """Um relatorio como a sincronizacao deixa: na Raiz, sem acesso dado a ninguem."""
    report = Report(
        name=name,
        collection_id=ensure_root_collection(db_session).id,
        powerbi_connection_id=connection["id"],
        pbi_workspace_id="pbi-ws-1",
        pbi_report_id=pbi_report,
        pbi_dataset_id=dataset,
        source="sync",
    )
    db_session.add(report)
    db_session.commit()
    return report.id


def test_administrador_ve_os_relatorios_importados_sem_o_nome_da_raiz(client, db_session):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    _report(client, admin, _workspace(client, admin, "Comercial"), connection, "Vendas")
    _imported_report(db_session, connection, "Importado", "pbi-importado")

    reports = client.get("/home/reports", headers=admin).json()

    assert [(r["name"], r["collection_name"], r["pending"]) for r in reports] == [
        ("Importado", "", True),
        ("Vendas", "Comercial", False),
    ]


def test_quem_nao_e_administrador_nao_ve_os_relatorios_importados(client, db_session):
    admin, _ = _register_and_login(client)
    _imported_report(db_session, _connection(client, admin), "Importado", "pbi-importado")
    outro, _ = _register_and_login(client, "outro@example.com")

    assert client.get("/home/reports", headers=outro).json() == []


def test_cadastro_em_colecao_representa_o_mesmo_relatorio_importado(client, db_session):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    _imported_report(db_session, connection, "Carteira", "pbi-carteira")
    cadastrado = _same_powerbi_report(client, admin, _workspace(client, admin, "Comercial"), connection, "Carteira")

    reports = client.get("/home/reports", headers=admin).json()

    assert [(r["id"], r["collection_name"], r["pending"]) for r in reports] == [(cadastrado["id"], "Comercial", False)]


def test_favorito_importado_aparece_para_o_administrador(client, db_session):
    admin, _ = _register_and_login(client)
    report_id = _imported_report(db_session, _connection(client, admin), "Importado", "pbi-importado")
    assert client.post(f"/favorites/{report_id}", headers=admin).status_code == 201

    assert [r["id"] for r in client.get("/favorites/", headers=admin).json()] == [report_id]


def test_quem_tem_o_catalogo_ve_todos_mas_so_abre_o_que_pode(client, db_session):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    secreta = _workspace(client, admin, "Diretoria")
    aberta = _workspace(client, admin, "Comercial")
    _report(client, admin, secreta, connection, "Folha")
    _report(client, admin, aberta, connection, "Vendas")
    _imported_report(db_session, connection, "Importado", "pbi-importado")
    _tirar_acesso_do_grupo_padrao(client, admin, secreta)
    outro, outro_id = _register_and_login(client, "outro@example.com")
    db_session.add(AccessGrant(user_id=outro_id, permission_key="relatorio.catalogo"))
    db_session.commit()

    reports = client.get("/home/reports", headers=outro).json()

    assert [(r["name"], r["can_open"], r["collection_name"], r["pending"]) for r in reports] == [
        ("Folha", False, "", False),
        ("Importado", False, "", True),
        ("Vendas", True, "Comercial", False),
    ]
    # O que ela nao abre fica fora das abas de destaque
    assert [r["name"] for r in client.get("/home/recommended", headers=outro).json()] == ["Vendas"]


def _sem_power_bi(monkeypatch):
    monkeypatch.setattr(
        "app.core.powerbi.get_refresh_info",
        lambda *args: {"last_refresh": "2026-01-02T10:00:00Z", "next_refresh": "2026-01-03T10:00:00+00:00", "last_status": "Completed"},
    )


def test_o_cartao_diz_o_modelo_e_o_que_a_pessoa_pode_fazer(client, db_session):
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    _imported_report(db_session, connection, "Importado", "pbi-importado", dataset="modelo-1")

    [card] = client.get("/home/reports", headers=admin).json()

    assert card["in_root"] and card["dataset_id"] and card["dataset_name"]
    assert all(card[k] for k in ("can_share", "can_folders", "can_security", "can_refresh", "can_history"))


def test_sobre_traz_a_atualizacao_e_o_modelo(client, db_session, monkeypatch):
    _sem_power_bi(monkeypatch)
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    report_id = _imported_report(db_session, connection, "Importado", "pbi-importado", dataset="modelo-sobre")

    about = client.get(f"/home/about/report/{report_id}", headers=admin)

    assert about.status_code == 200, about.text
    about = about.json()
    assert about["connection_name"] == "Conta" and about["last_refresh_status"] == "Completed"
    assert about["next_refresh_at"] and about["show_access"]
    assert about["item"]["dataset_name"]


def test_sobre_de_quem_so_ve_nao_mostra_quem_tem_acesso_e_o_resto_e_negado(client, db_session, monkeypatch):
    _sem_power_bi(monkeypatch)
    admin, _ = _register_and_login(client)
    connection = _connection(client, admin)
    vendas = _report(client, admin, _workspace(client, admin, "Comercial"), connection, "Vendas")
    importado = _imported_report(db_session, connection, "Importado", "pbi-importado", dataset="modelo-negado")
    outro, _ = _register_and_login(client, "outro@example.com")

    about = client.get(f"/home/about/report/{vendas['id']}", headers=outro).json()

    assert about["show_access"] is False and about["item"]["access"] == {"count": 0, "people": []}
    assert client.get(f"/home/about/report/{importado}", headers=outro).status_code == 404


def test_contas_para_sincronizar_so_para_quem_pode(client):
    admin, _ = _register_and_login(client)
    _connection(client, admin)
    outro, _ = _register_and_login(client, "outro@example.com")

    assert [c["name"] for c in client.get("/home/sync-connections", headers=admin).json()] == ["Conta"]
    assert client.get("/home/sync-connections", headers=outro).json() == []


def test_pagina_de_capa_e_gravada_vai_para_o_embed_e_pode_voltar_ao_padrao(client):
    admin, _ = _register_and_login(client)
    ws = _workspace(client, admin, "Comercial")
    report = _report(client, admin, ws, _connection(client, admin), "Vendas")
    url = f"/workspaces/{ws['id']}/reports/{report['id']}"
    assert report["cover_page"] is None

    assert client.put(url, json={"cover_page": "ReportSection2"}, headers=admin).json()["cover_page"] == "ReportSection2"
    assert client.put(url, json={"name": "Vendas 2"}, headers=admin).json()["cover_page"] == "ReportSection2"
    assert client.put(url, json={"cover_page": None}, headers=admin).json()["cover_page"] is None


def test_o_nivel_no_relatorio_vale_no_modelo_dele_e_sai_junto(client):
    admin, _ = _register_and_login(client)
    ws = _workspace(client, admin, "Comercial")
    conn = _connection(client, admin)
    report = client.post(
        f"/workspaces/{ws['id']}/reports",
        json={"name": "Vendas", "powerbi_connection_id": conn["id"], "pbi_workspace_id": "w1", "pbi_report_id": "r1", "pbi_dataset_id": "d1"},
        headers=admin,
    ).json()
    ana, ana_id = _register_and_login(client, "ana@example.com")

    def card(preset):
        url = f"/access-panel/report/{report['id']}/user/{ana_id}"
        assert client.put(url, json={"preset": preset} if preset else {"permissions": []}, headers=admin).status_code == 200
        found = client.get("/home/reports", headers=ana).json()
        return found[0] if found else None

    ver = card("ver")
    assert (ver["can_refresh"], ver["can_history"]) == (False, False)
    gerenciar = card("gerenciar")
    assert (gerenciar["can_refresh"], gerenciar["can_history"], gerenciar["can_security"]) == (True, True, False)
    administrar = card("administrar")
    assert (administrar["can_refresh"], administrar["can_history"], administrar["can_security"]) == (True, True, True)
    # Quem tem poder sobre o modelo nao aponta o relatorio para outro
    url = f"/workspaces/{ws['id']}/reports/{report['id']}"
    assert client.put(url, json={"pbi_dataset_id": "outro"}, headers=ana).status_code == 403
    assert client.put(url, json={"name": "Vendas 2"}, headers=ana).status_code == 200
    # Sem o acesso direto o relatorio some, e o poder sobre o modelo sai junto
    assert card(None) is None


def test_avisa_por_email_so_quem_acabou_de_receber_o_acesso(client, monkeypatch):
    from app.core import account_emails

    enviados = []
    monkeypatch.setattr(account_emails, "send_shared_email", lambda *args: enviados.append(args[2]))
    admin, _ = _register_and_login(client)
    ws = _workspace(client, admin, "Comercial")
    report = _report(client, admin, ws, _connection(client, admin), "Vendas")
    _, ana_id = _register_and_login(client, "ana@example.com")
    url = f"/access-panel/report/{report['id']}/user/{ana_id}"

    assert client.put(url, json={"preset": "ver"}, headers=admin).json().get("notified") is None
    client.put(url, json={"permissions": []}, headers=admin)
    assert enviados == []
    assert client.put(url, json={"preset": "ver", "notify": True}, headers=admin).json()["notified"] is True
    # Mudar o nivel depois nao manda outro
    client.put(url, json={"preset": "exportar", "notify": True}, headers=admin)
    assert enviados == ["ana@example.com"]
