"""QA: IDOR -- assinatura, alerta e conversa de IA de OUTRA pessoa ou de OUTRA colecao, acessados pela URL.

Regra esperada: nunca devolver, editar, excluir ou disparar o que nao e da pessoa / nao esta na colecao da URL
(403 ou 404, nunca 200/202/204), e nunca vazar o conteudo no corpo do erro."""

import pytest

from app.models.ai_conversation import AIConversation, AIMessage
from app.models.alert import ReportAlert
from app.models.subscription import ReportSubscription
from app.models.user import User
from app.core.workspace_deps import ensure_default_group_access  # noqa: F401
from tests.access_helpers import dar_permissoes_do_grupo
from tests.test_modulos_alertas_e_assinaturas import _alerta
from tests.test_subscriptions_api import _criar, cenario  # noqa: F401  (cenario e fixture)
from tests.test_ai_history import _headers as _h_ia

NEGADO = (403, 404)


def _sub(client, c, ws, rel):
    resp = _criar(client, c, headers=c.admin, ws=ws, rel=rel)
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


class TestAssinatura:
    def test_de_outra_pessoa_na_mesma_colecao(self, client, cenario):
        sid = _sub(client, cenario, cenario.ws_a, cenario.rel_a)  # criada pelo admin; `pessoa` e so editora
        base = f"/workspaces/{cenario.ws_a['id']}/subscriptions/{sid}"
        assert client.get(base, headers=cenario.pessoa).status_code in NEGADO
        assert client.put(base, json={"name": "hackeada"}, headers=cenario.pessoa).status_code in NEGADO
        assert client.post(base + "/run", headers=cenario.pessoa).status_code in NEGADO
        assert client.get(base + "/runs", headers=cenario.pessoa).status_code in NEGADO
        assert client.delete(base, headers=cenario.pessoa).status_code in NEGADO

    def test_de_outra_colecao_trocando_o_id_na_url(self, client, cenario):
        sid = _sub(client, cenario, cenario.ws_b, cenario.rel_b)
        base = f"/workspaces/{cenario.ws_a['id']}/subscriptions/{sid}"  # colecao A + id da B
        for resp in (
            client.get(base, headers=cenario.pessoa),
            client.put(base, json={"name": "x"}, headers=cenario.pessoa),
            client.post(base + "/run", headers=cenario.pessoa),
            client.get(base + "/runs", headers=cenario.pessoa),
            client.delete(base, headers=cenario.pessoa),
            client.get(base, headers=cenario.admin),  # nem o admin alcanca pela colecao errada
        ):
            assert resp.status_code in NEGADO

    def test_colecao_em_que_so_le_nao_expoe_nem_lista(self, client, cenario):
        sid = _sub(client, cenario, cenario.ws_b, cenario.rel_b)
        base = f"/workspaces/{cenario.ws_b['id']}/subscriptions"
        assert client.get(f"{base}/{sid}", headers=cenario.pessoa).status_code in NEGADO
        lista = client.get(base, headers=cenario.pessoa)
        assert lista.status_code in (200, 403) and (lista.status_code == 403 or lista.json() == [])

    def test_sem_login(self, client, cenario):
        sid = _sub(client, cenario, cenario.ws_a, cenario.rel_a)
        assert client.get(f"/workspaces/{cenario.ws_a['id']}/subscriptions/{sid}").status_code == 401

    def test_id_inexistente_e_negado_sem_500(self, client, cenario):
        assert client.get(f"/workspaces/{cenario.ws_a['id']}/subscriptions/99999", headers=cenario.pessoa).status_code in NEGADO


class TestAlerta:
    def _alerta_de(self, db_session, rel, email):
        return _alerta(db_session, rel, criado_por_email=email)

    def test_de_outra_pessoa_na_mesma_colecao(self, client, cenario, db_session):
        aid = self._alerta_de(db_session, cenario.rel_a, "admin@empresa.com")
        base = f"/workspaces/{cenario.ws_a['id']}/alerts/{aid}"
        assert client.put(base, json={"name": "hackeado"}, headers=cenario.pessoa).status_code in NEGADO
        assert client.post(base + "/check", headers=cenario.pessoa).status_code in NEGADO
        assert client.delete(base, headers=cenario.pessoa).status_code in NEGADO
        assert db_session.get(ReportAlert, aid).name == "Meta"

    def test_de_outra_colecao_trocando_o_id_na_url(self, client, cenario, db_session):
        aid = self._alerta_de(db_session, cenario.rel_b, "admin@empresa.com")
        base = f"/workspaces/{cenario.ws_a['id']}/alerts/{aid}"
        for resp in (
            client.put(base, json={"name": "x"}, headers=cenario.pessoa),
            client.post(base + "/check", headers=cenario.pessoa),
            client.delete(base, headers=cenario.pessoa),
            client.delete(base, headers=cenario.admin),
        ):
            assert resp.status_code in NEGADO
        assert db_session.get(ReportAlert, aid) is not None

    def test_lista_do_relatorio_de_outra_colecao(self, client, cenario, db_session):
        self._alerta_de(db_session, cenario.rel_b, "admin@empresa.com")
        url = f"/workspaces/{cenario.ws_a['id']}/reports/{cenario.rel_b['id']}/alerts"
        resp = client.get(url, headers=cenario.pessoa)
        assert resp.status_code in NEGADO


class TestConversaDeIA:
    @pytest.fixture
    def duas_pessoas(self, client, db_session):
        admin = _h_ia(client, "admin@example.com")
        ana, beto = _h_ia(client, "ana@example.com"), _h_ia(client, "beto@example.com")
        for email in ("ana@example.com", "beto@example.com"):
            g = client.post("/groups/", json={"name": f"G {email}"}, headers=admin).json()["id"]
            client.post(f"/groups/{g}/members", json={"email": email}, headers=admin)
            dar_permissoes_do_grupo(client, admin, g, ["ia.usar"])
        dono = db_session.query(User).filter(User.email == "ana@example.com").one()
        conversa = AIConversation(user_id=dono.id, title="Segredo da Ana")
        db_session.add(conversa)
        db_session.commit()
        db_session.add(AIMessage(conversation_id=conversa.id, role="user", content="salario do diretor?"))
        db_session.commit()
        return SimpleNS(admin=admin, ana=ana, beto=beto, cid=conversa.id)

    def test_dono_ve(self, client, duas_pessoas):
        r = client.get(f"/ai/conversations/{duas_pessoas.cid}", headers=duas_pessoas.ana)
        assert r.status_code == 200 and r.json()["messages"][0]["content"] == "salario do diretor?"

    def test_outra_pessoa_nao_le_nem_apaga(self, client, duas_pessoas, db_session):
        url = f"/ai/conversations/{duas_pessoas.cid}"
        leitura = client.get(url, headers=duas_pessoas.beto)
        assert leitura.status_code == 404 and "salario" not in leitura.text and "Segredo" not in leitura.text
        assert client.delete(url, headers=duas_pessoas.beto).status_code == 404
        assert db_session.get(AIConversation, duas_pessoas.cid) is not None

    def test_nem_o_admin_le_a_conversa_de_outra_pessoa(self, client, duas_pessoas):
        assert client.get(f"/ai/conversations/{duas_pessoas.cid}", headers=duas_pessoas.admin).status_code == 404

    def test_lista_so_tem_as_proprias(self, client, duas_pessoas):
        assert client.get("/ai/conversations/", headers=duas_pessoas.beto).json() == []

    def test_continuar_conversa_alheia_pelo_chat_e_recusado(self, client, duas_pessoas):
        r = client.post("/ai/chat", json={"message": "oi", "conversation_id": duas_pessoas.cid}, headers=duas_pessoas.beto)
        assert r.status_code in (400, 403, 404, 422)

    def test_apagar_tudo_nao_apaga_a_dos_outros(self, client, duas_pessoas, db_session):
        client.delete("/ai/conversations/", headers=duas_pessoas.beto)
        assert db_session.get(AIConversation, duas_pessoas.cid) is not None

    def test_sem_login(self, client, duas_pessoas):
        assert client.get(f"/ai/conversations/{duas_pessoas.cid}").status_code == 401


class SimpleNS:
    def __init__(self, **kw):
        self.__dict__.update(kw)


class TestControlesPositivos:
    """Garante que os testes acima nao passam por engano (URL errada = 404 para todo mundo)."""

    def test_assinatura_do_proprio_dono_funciona(self, client, cenario):
        sid = _sub(client, cenario, cenario.ws_a, cenario.rel_a)
        base = f"/workspaces/{cenario.ws_a['id']}/subscriptions/{sid}"
        assert client.get(base, headers=cenario.admin).status_code == 200
        assert client.get(base + "/runs", headers=cenario.admin).status_code == 200

    def test_alerta_do_proprio_dono_funciona(self, client, cenario, db_session):
        aid = _alerta(db_session, cenario.rel_a, criado_por_email="admin@empresa.com")
        resp = client.put(f"/workspaces/{cenario.ws_a['id']}/alerts/{aid}", json={"name": "Novo"}, headers=cenario.admin)
        assert resp.status_code == 200, resp.text
