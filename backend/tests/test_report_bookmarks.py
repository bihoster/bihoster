"""Indicadores pessoais. Dados ficticios; o Power BI nunca e chamado."""

import pytest

from app.models.report import Report
from app.models.report_bookmark import ReportBookmark
from app.models.user import User
from app.routers import report_bookmarks

PASSWORD = "SenhaForte123"


def _entrar(client, email):
    client.post("/auth/register", json={"name": email.split("@")[0], "email": email, "password": PASSWORD})
    token = client.post("/auth/login", json={"email": email, "password": PASSWORD}).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def cena(client, db_session, make_workspace):
    """Uma colecao com os relatorios A e B; ana e beto veem os dois, caio nao ve nenhum."""
    pessoas = {nome: _entrar(client, f"{nome}@example.com") for nome in ("admin", "ana", "beto", "caio")}
    ids = {u.email.split("@")[0]: u.id for u in db_session.query(User).all()}
    financeiro = make_workspace("Financeiro")
    outra = make_workspace("Comercial")

    def relatorio(nome):
        r = Report(collection_id=financeiro.id, name=nome, pbi_workspace_id="ws", pbi_report_id=f"rep-{nome}")
        db_session.add(r)
        db_session.commit()
        return r.id

    a, b = relatorio("A"), relatorio("B")
    for quem in ("ana", "beto"):
        for rid in (a, b):
            resposta = client.put(
                f"/report-access/{rid}/users/{ids[quem]}", json={"permissions": ["relatorio.ver"]}, headers=pessoas["admin"]
            )
            assert resposta.status_code < 300, resposta.text
    return {**pessoas, "ids": ids, "ws": financeiro.id, "outra": outra.id, "a": a, "b": b}


def _url(cena, rid=None, bookmark=None, ws=None):
    base = f"/workspaces/{ws or cena['ws']}/reports/{rid or cena['a']}/bookmarks"
    return base if bookmark is None else f"{base}/{bookmark}"


def _criar(client, cena, quem="ana", rid=None, **campos):
    dados = {"name": "Minha visão", "state": "estado-ficticio", **campos}
    return client.post(_url(cena, rid), json=dados, headers=cena[quem])


def _lista(client, cena, quem="ana", rid=None):
    resposta = client.get(_url(cena, rid), headers=cena[quem])
    assert resposta.status_code == 200, resposta.text
    return resposta.json()


def test_salvar_listar_atualizar_e_excluir(client, cena):
    criado = _criar(client, cena, name="  Sul  ")
    assert criado.status_code == 201, criado.text
    item = criado.json()
    assert item["name"] == "Sul" and item["state"] == "estado-ficticio" and item["is_default"] is False
    assert item["created_at"].endswith("Z")
    assert _lista(client, cena) == [item]
    assert _lista(client, cena, rid=cena["b"]) == []

    alterado = client.put(_url(cena, bookmark=item["id"]), json={"name": "Norte"}, headers=cena["ana"])
    assert alterado.status_code == 200, alterado.text
    assert alterado.json()["name"] == "Norte" and alterado.json()["state"] == "estado-ficticio"
    alterado = client.put(_url(cena, bookmark=item["id"]), json={"state": "novo"}, headers=cena["ana"])
    assert alterado.json()["state"] == "novo" and alterado.json()["name"] == "Norte"

    assert client.delete(_url(cena, bookmark=item["id"]), headers=cena["ana"]).status_code == 204
    assert _lista(client, cena) == []


@pytest.mark.parametrize("outro", ["beto", "admin"])
def test_so_a_propria_pessoa_ve_e_mexe(client, cena, outro):
    bid = _criar(client, cena, is_default=True).json()["id"]
    assert _lista(client, cena, outro) == []
    assert client.put(_url(cena, bookmark=bid), json={"name": "x"}, headers=cena[outro]).status_code == 404
    assert client.delete(_url(cena, bookmark=bid), headers=cena[outro]).status_code == 404
    # O padrao de outra pessoa nao e mexido quando esta salva o dela
    assert _criar(client, cena, outro, is_default=True).status_code == 201
    mine = _lista(client, cena)
    assert [(i["name"], i["is_default"]) for i in mine] == [("Minha visão", True)]


def test_indicador_de_um_relatorio_nao_e_alcancado_por_outro(client, cena):
    bid = _criar(client, cena).json()["id"]
    assert client.put(_url(cena, cena["b"], bid), json={"name": "x"}, headers=cena["ana"]).status_code == 404
    assert client.delete(_url(cena, cena["b"], bid), headers=cena["ana"]).status_code == 404


def test_sem_acesso_ao_relatorio_e_403_em_todas_as_rotas(client, cena):
    bid = _criar(client, cena).json()["id"]
    caio = cena["caio"]
    assert client.get(_url(cena), headers=caio).status_code == 403
    assert _criar(client, cena, "caio").status_code == 403
    assert client.put(_url(cena, bookmark=bid), json={"name": "x"}, headers=caio).status_code == 403
    assert client.delete(_url(cena, bookmark=bid), headers=caio).status_code == 403


def test_quem_perde_o_acesso_deixa_de_ler_o_que_salvou(client, cena):
    _criar(client, cena)
    resposta = client.put(f"/report-access/{cena['a']}/users/{cena['ids']['ana']}", json={"permissions": []}, headers=cena["admin"])
    assert resposta.status_code < 300, resposta.text
    assert client.get(_url(cena), headers=cena["ana"]).status_code == 403


def test_relatorio_fora_da_colecao_do_caminho(client, cena):
    assert client.get(_url(cena, ws=cena["outra"]), headers=cena["admin"]).status_code == 404
    assert client.get(_url(cena, ws=cena["outra"]), headers=cena["ana"]).status_code == 403
    assert client.get(_url(cena, rid=9999), headers=cena["admin"]).status_code == 404


def test_sem_entrar_nao_passa(client, cena):
    assert client.get(_url(cena)).status_code == 401


def test_no_maximo_20_por_pessoa_por_relatorio(client, cena):
    for i in range(20):
        assert _criar(client, cena, name=f"V{i}").status_code == 201
    cheio = _criar(client, cena, is_default=True)
    assert cheio.status_code == 409 and "20" in cheio.json()["detail"]
    assert len(_lista(client, cena)) == 20
    assert _criar(client, cena, "beto").status_code == 201
    assert _criar(client, cena, rid=cena["b"]).status_code == 201


def test_um_so_padrao(client, cena):
    um = _criar(client, cena, name="um", is_default=True).json()["id"]
    dois = _criar(client, cena, name="dois", is_default=True).json()["id"]
    em_b = _criar(client, cena, rid=cena["b"], is_default=True).json()["id"]

    def padroes(rid=None):
        return [i["id"] for i in _lista(client, cena, rid=rid) if i["is_default"]]

    assert padroes() == [dois]
    client.put(_url(cena, bookmark=um), json={"is_default": True}, headers=cena["ana"])
    assert padroes() == [um]
    client.put(_url(cena, bookmark=um), json={"name": "outro nome"}, headers=cena["ana"])
    assert padroes() == [um]
    client.put(_url(cena, bookmark=um), json={"is_default": False}, headers=cena["ana"])
    assert padroes() == []
    assert padroes(cena["b"]) == [em_b]


def test_pedidos_simultaneos_nao_criam_dois_padroes(client, cena, monkeypatch):
    um = _criar(client, cena, name="um", is_default=True).json()["id"]
    dois = _criar(client, cena, name="dois").json()["id"]
    # Simula o outro pedido que marcou o padrao depois de este ja ter desmarcado o anterior
    monkeypatch.setattr(report_bookmarks, "_clear_default", lambda *args: None)

    assert _criar(client, cena, name="tres", is_default=True).status_code == 409
    assert client.put(_url(cena, bookmark=dois), json={"is_default": True}, headers=cena["ana"]).status_code == 409
    assert [(i["id"], i["is_default"]) for i in _lista(client, cena)] == [(um, True), (dois, False)]


@pytest.mark.parametrize(
    "campos",
    [{"name": "   "}, {"name": "x" * 61}, {"state": ""}, {"state": "x" * (200 * 1024 + 1)}, {"state": "é" * (100 * 1024 + 1)}],
)
def test_nome_e_estado_fora_dos_limites(client, cena, campos):
    recusado = _criar(client, cena, **campos)
    assert recusado.status_code == 400 and isinstance(recusado.json()["detail"], str)
    assert _lista(client, cena) == []
    bid = _criar(client, cena, is_default=True).json()["id"]
    assert client.put(_url(cena, bookmark=bid), json=campos, headers=cena["ana"]).status_code == 400


def test_nos_limites_passa(client, cena):
    assert _criar(client, cena, name="x" * 60, state="y" * (200 * 1024)).status_code == 201


def test_excluir_relatorio_apaga_os_indicadores_dele(client, db_session, cena):
    _criar(client, cena)
    _criar(client, cena, "beto")
    _criar(client, cena, rid=cena["b"])
    assert client.delete(f"/workspaces/{cena['ws']}/reports/{cena['a']}", headers=cena["admin"]).status_code == 204
    assert [b.report_id for b in db_session.query(ReportBookmark).all()] == [cena["b"]]


def test_excluir_pessoa_apaga_os_indicadores_dela(client, db_session, cena):
    _criar(client, cena)
    _criar(client, cena, "beto")
    assert client.delete(f"/users/{cena['ids']['ana']}", headers=cena["admin"]).status_code == 204
    assert [b.user_id for b in db_session.query(ReportBookmark).all()] == [cena["ids"]["beto"]]
