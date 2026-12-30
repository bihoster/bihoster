"""Permissoes unificadas, parte 3: assinaturas por e-mail e alertas cobrados pelo item do catálogo, dado no relatório.
Mesma prova da parte 2: quem tem só um item faz aquilo e o que ele exige (criar assinatura exige ver as assinaturas),
e mais nada. Corpo vazio de propósito: sem permissão a rota responde 403 antes de olhar o corpo.

A assinatura e o alerta do cenário são da própria pessoa, porque os itens simples valem para o que ela criou."""

import pytest

from app.core import subscription_runner
from app.core.access_catalog import PRESETS, with_implied
from app.models.alert import ReportAlert
from app.models.report import Report
from app.models.settings import AppSettings
from app.models.subscription import ReportSubscription
from tests.conftest import dar_na_colecao

PASSWORD = "SenhaForte123"

# (método, caminho, item exigido); {ws}, {rel}, {ass} e {ale} viram os ids do cenário. Apagar fica por último.
ROTAS = [
    ("get", "/workspaces/{ws}/reports/{rel}/subscriptions", "assinatura.ver"),
    ("post", "/workspaces/{ws}/reports/{rel}/subscriptions", "assinatura.criar"),
    ("get", "/workspaces/{ws}/subscriptions/{ass}", "assinatura.ver"),
    ("put", "/workspaces/{ws}/subscriptions/{ass}", "assinatura.editar"),
    ("post", "/workspaces/{ws}/subscriptions/{ass}/run", "assinatura.executar"),
    ("get", "/workspaces/{ws}/subscriptions/{ass}/runs", "assinatura.ver"),
    ("get", "/workspaces/{ws}/reports/{rel}/alerts", "alerta.ver"),
    ("get", "/workspaces/{ws}/reports/{rel}/measures", "alerta.ver"),
    ("post", "/workspaces/{ws}/reports/{rel}/alerts", "alerta.criar"),
    ("put", "/workspaces/{ws}/alerts/{ale}", "alerta.editar"),
    ("delete", "/workspaces/{ws}/subscriptions/{ass}", "assinatura.excluir"),
    ("delete", "/workspaces/{ws}/alerts/{ale}", "alerta.excluir"),
]
CHAVES = sorted({chave for _, _, chave in ROTAS})
# A lista da coleção abre para quem vê algum relatório dela; o item decide o que aparece
LISTA = "/workspaces/{ws}/subscriptions"


@pytest.fixture(autouse=True)
def _sem_envio_de_verdade(monkeypatch):
    monkeypatch.setattr(subscription_runner, "start_run_thread", lambda *args, **kwargs: None)


def _entrar(client, email):
    client.post("/auth/register", json={"name": email.split("@")[0], "email": email, "password": PASSWORD})
    token = client.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def _itens(db, ws, pessoa_id, nome):
    """Um relatório na coleção, com uma assinatura e um alerta criados pela pessoa."""
    report = Report(collection_id=ws, name=nome, pbi_workspace_id="ws", pbi_report_id=nome)
    db.add(report)
    db.commit()
    assinatura = ReportSubscription(
        report_id=report.id, created_by_id=pessoa_id, recipients_json='["a@example.com"]', days_json="[0]", times_json='["08:00"]'
    )
    alerta = ReportAlert(report_id=report.id, created_by_id=pessoa_id, measure_name="Total", condition=">", threshold=1)
    db.add_all([assinatura, alerta])
    db.commit()
    return {"rel": report.id, "ass": assinatura.id, "ale": alerta.id}


@pytest.fixture
def cenario(client, db_session):
    admin = _entrar(client, "admin@example.com")
    pessoa = _entrar(client, "pessoa@example.com")
    ws = client.post("/workspaces/", json={"name": "Vendas"}, headers=admin).json()["id"]
    pessoa_id = next(u["id"] for u in client.get("/users/", headers=admin).json() if u["email"] == "pessoa@example.com")
    # Com a lista de domínios preenchida, editar e enviar não dependem de "enviar para qualquer domínio"
    settings = db_session.get(AppSettings, 1)
    if settings is None:
        settings = AppSettings(id=1)
        db_session.add(settings)
    settings.email_allowed_domains = "example.com"
    db_session.commit()
    return {"admin": admin, "pessoa": pessoa, "pessoa_id": pessoa_id, "ws": ws, **_itens(db_session, ws, pessoa_id, "Painel")}


def _dar(client, c, chaves, rel=None):
    resp = client.put(
        f"/access-panel/report/{rel or c['rel']}/user/{c['pessoa_id']}", json={"permissions": chaves}, headers=c["admin"]
    )
    assert resp.status_code == 200, resp.text


def _chamar(client, c, metodo, caminho, quem="pessoa"):
    url = caminho.format(ws=c["ws"], rel=c["rel"], ass=c["ass"], ale=c["ale"])
    return client.request(metodo.upper(), url, json={}, headers=c[quem])


def _ids_na_lista(client, c, ws=None):
    resp = client.get(LISTA.format(ws=ws or c["ws"]), headers=c["pessoa"])
    assert resp.status_code == 200, resp.text
    return [item["id"] for item in resp.json()]


class TestSemPermissao:
    @pytest.mark.parametrize("metodo,caminho,chave", ROTAS)
    def test_quem_so_ve_o_relatorio_recebe_403(self, client, cenario, metodo, caminho, chave):
        _dar(client, cenario, ["relatorio.ver"])
        assert _chamar(client, cenario, metodo, caminho).status_code == 403

    def test_quem_so_ve_o_relatorio_recebe_a_lista_vazia(self, client, cenario):
        _dar(client, cenario, ["relatorio.ver"])
        assert _ids_na_lista(client, cenario) == []

    def test_sem_acesso_a_nenhum_relatorio_nem_a_lista_abre(self, client, cenario):
        assert _chamar(client, cenario, "get", LISTA).status_code == 403

    @pytest.mark.parametrize("metodo,caminho,chave", ROTAS + [("get", LISTA, "assinatura.ver")])
    def test_administrador_da_plataforma_passa_em_todas(self, client, cenario, metodo, caminho, chave):
        assert _chamar(client, cenario, metodo, caminho, quem="admin").status_code != 403


class TestCadaItemFazSoOQueDiz:
    @pytest.mark.parametrize("chave", CHAVES)
    def test_um_item_libera_so_as_rotas_dele_e_as_do_que_ele_exige(self, client, cenario, chave):
        _dar(client, cenario, [chave])
        liberadas = set(with_implied([chave]))
        esperada = [cenario["ass"]] if "assinatura.ver" in liberadas else []
        assert _ids_na_lista(client, cenario) == esperada

        for metodo, caminho, exigida in ROTAS:
            status = _chamar(client, cenario, metodo, caminho).status_code
            if exigida in liberadas:
                assert status != 403, (metodo, caminho)
            else:
                assert status == 403, (metodo, caminho, chave)

    def test_assinatura_e_alerta_sao_independentes(self, client, cenario):
        _dar(client, cenario, ["assinatura.criar", "assinatura.editar", "assinatura.excluir", "assinatura.executar"])
        assert _chamar(client, cenario, "get", "/workspaces/{ws}/reports/{rel}/alerts").status_code == 403

        _dar(client, cenario, ["alerta.criar"])
        assert _chamar(client, cenario, "get", "/workspaces/{ws}/reports/{rel}/subscriptions").status_code == 403
        assert _ids_na_lista(client, cenario) == []

    def test_item_dado_em_outra_colecao_nao_vale_aqui(self, client, cenario, db_session):
        outra = client.post("/workspaces/", json={"name": "Outra"}, headers=cenario["admin"]).json()["id"]
        de_la = _itens(db_session, outra, cenario["pessoa_id"], "De la")
        _dar(client, cenario, ["assinatura.ver", "alerta.ver"], rel=de_la["rel"])

        assert _chamar(client, cenario, "get", LISTA).status_code == 403
        assert _chamar(client, cenario, "get", "/workspaces/{ws}/reports/{rel}/subscriptions").status_code == 403
        assert _ids_na_lista(client, cenario, ws=outra) == [de_la["ass"]]
        url = f"/workspaces/{outra}/reports/{de_la['rel']}/alerts"
        assert client.get(url, headers=cenario["pessoa"]).status_code == 200


class TestQuemJaEraEditorOuAdministradorContinuaIgual:
    def _grupo_com(self, client, c, db, chaves):
        grupo = client.post("/groups/", json={"name": "G"}, headers=c["admin"]).json()["id"]
        client.post(f"/groups/{grupo}/members", json={"email": "pessoa@example.com"}, headers=c["admin"])
        dar_na_colecao(db, c["ws"], chaves, group_id=grupo)

    def test_editor_continua_com_tudo_de_assinaturas_e_alertas(self, client, cenario, db_session):
        self._grupo_com(client, cenario, db_session, list(PRESETS["editor"]))
        assert _ids_na_lista(client, cenario) == [cenario["ass"]]
        for metodo, caminho, _ in ROTAS:
            assert _chamar(client, cenario, metodo, caminho).status_code != 403, (metodo, caminho)

    def test_leitor_continua_sem_nada(self, client, cenario, db_session):
        self._grupo_com(client, cenario, db_session, list(PRESETS["leitor"]))
        assert _ids_na_lista(client, cenario) == []
        for metodo, caminho, _ in ROTAS:
            assert _chamar(client, cenario, metodo, caminho).status_code == 403, (metodo, caminho)


class TestListaDeDominios:
    """A regra "sem lista de domínios, só quem pode enviar para qualquer domínio cria" é provada de ponta a ponta em
    test_subscriptions_api.py; aqui fica só o que os atalhos da tela ligam."""

    def test_atalho_administrador_da_colecao_inclui_qualquer_dominio_e_o_editor_nao(self):
        assert "assinatura.qualquer-dominio" in PRESETS["administrador"]
        assert "assinatura.qualquer-dominio" not in PRESETS["editor"]


class TestVisaoDoPortalTodo:
    def test_ver_as_assinaturas_de_todas_as_colecoes(self, client, cenario):
        assert client.get("/subscriptions/", headers=cenario["pessoa"]).status_code == 403

        client.put(
            f"/access/users/{cenario['pessoa_id']}",
            json={"blocks": [{"workspace_id": None, "permissions": ["assinatura.todas"]}]},
            headers=cenario["admin"],
        )
        assert client.get("/subscriptions/", headers=cenario["pessoa"]).status_code == 200

    def test_ver_assinaturas_numa_colecao_nao_da_a_visao_do_portal(self, client, cenario):
        _dar(client, cenario, ["assinatura.ver"])
        assert client.get("/subscriptions/", headers=cenario["pessoa"]).status_code == 403
