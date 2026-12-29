"""E-mail dos servicos pelo portal. Nenhuma mensagem sai de verdade: o envio e trocado por uma lista."""

import json
import time

import pytest

from app.core.config import settings
from app.routers import service_mail
from tests.test_service_catalog import _entrar

MAIL = {"to": "ana@example.com", "subject": "Novo cartão", "text": "Olá", "html": '<img src="cid:logo" alt="x"><p>Olá</p>'}


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(settings, "gateway_shared_secret", "segredo-de-teste-com-tamanho-suficiente-0123")
    monkeypatch.setattr(settings, "gateway_base_domain", "app.example.com")
    monkeypatch.setattr(service_mail, "send_email", lambda *args: calls.append(args))
    service_mail.forget()
    return calls


def _preparar(client, smtp=True):
    admin = _entrar(client, "admin@example.com")
    _entrar(client, "ana@example.com")
    body = {"name": "task", "slug": "taskhoster", "upstream_url": "http://taskhoster:8000"}
    client.post("/services/", json=body, headers=admin)
    if smtp:
        config = {"smtp_host": "smtp.example.com", "smtp_from_email": "avisos@example.com"}
        assert client.put("/settings/email", json=config, headers=admin).status_code == 200
    return admin


def _post(client, payload, path="/service-mail/taskhoster", slug="taskhoster", timestamp=None, signature=None):
    body = json.dumps(payload).encode()
    timestamp = str(int(time.time()) if timestamp is None else timestamp)
    headers = {"content-type": "application/json", "x-bh-timestamp": timestamp,
               "x-bh-signature": signature or service_mail.sign(slug, timestamp, body)}
    return client.post(path, content=body, headers=headers)


def test_envia_pelo_smtp_do_portal(client, sent):
    _preparar(client)
    assert _post(client, {}, "/service-mail/taskhoster/status").json() == {"configured": True}
    assert _post(client, MAIL).status_code == 204
    config, to, subject, text, attachments, page = sent[0]
    assert (config.host, to, subject) == ("smtp.example.com", ["ana@example.com"], "Novo cartão")
    # Sem logo no portal, o nome entra no lugar da imagem
    assert "cid:logo" not in page and "<strong>" in page


@pytest.mark.parametrize("changes", [
    {"signature": "assinatura-errada"},
    {"timestamp": 1000},
    {"slug": "n8n"},
])
def test_pedido_sem_assinatura_valida_e_recusado(client, sent, changes):
    _preparar(client)
    assert _post(client, MAIL, **changes).status_code == 403
    assert sent == []


def test_fora_da_lista_fixa_nao_envia(client, sent):
    _preparar(client)
    assert _post(client, MAIL, "/service-mail/n8n", slug="n8n").status_code == 403


def test_so_para_quem_tem_conta_ativa(client, sent, db_session):
    _preparar(client)
    assert _post(client, {**MAIL, "to": "fora@outro.com"}).status_code == 403
    from app.models.user import User

    db_session.query(User).filter(User.email == "ana@example.com").update({"is_blocked": True})
    db_session.commit()
    assert _post(client, MAIL).status_code == 403
    assert sent == []


def test_servico_desligado_ou_sem_smtp(client, sent):
    admin = _preparar(client, smtp=False)
    assert _post(client, {}, "/service-mail/taskhoster/status").json() == {"configured": False}
    assert _post(client, MAIL).status_code == 409
    service_id = client.get("/services/", headers=admin).json()[0]["id"]
    client.put(f"/services/{service_id}", json={"enabled": False}, headers=admin)
    assert _post(client, MAIL).status_code == 403


def test_limite_de_envios(client, sent, monkeypatch):
    _preparar(client)
    monkeypatch.setattr(service_mail, "LIMITS", ((2, 60),))
    assert [_post(client, MAIL).status_code for _ in range(3)] == [204, 204, 429]


def test_sem_o_segredo_do_portao_nada_e_aceito(client, sent, monkeypatch):
    _preparar(client)
    monkeypatch.setattr(settings, "gateway_shared_secret", "")
    assert _post(client, MAIL).status_code == 403
