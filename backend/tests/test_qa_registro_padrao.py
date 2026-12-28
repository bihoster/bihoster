"""QA: autocadastro desligado por padrao e primeiro administrador.

Esperado depois da correcao: instalacao nova nasce com allow_registration=False; ainda assim a PRIMEIRA conta
(banco sem usuarios) consegue se cadastrar e vira administradora; depois disso o cadastro livre fica fechado ate
o admin ligar. Hoje o padrao e True: os testes de "padrao desligado" devem FALHAR."""

import pytest

from app.models.settings import AppSettings

pytestmark = pytest.mark.cadastro_padrao_real

SENHA = "SenhaForte123"


def _registrar(client, email):
    return client.post("/auth/register", json={"name": email.split("@")[0], "email": email, "password": SENHA})


def _token(client, email):
    return client.post("/auth/login", json={"email": email, "password": SENHA}).json()["access_token"]


def test_coluna_nasce_desligada():
    assert AppSettings.__table__.c.allow_registration.default.arg is False


def test_instalacao_com_conta_expoe_cadastro_desligado(client):
    # Ajustado pelo Dev Backend: o teste original pedia False em banco SEM contas, mas a tela de cadastro do frontend so
    # aparece quando /settings/ diz True. Sem contas o endpoint diz True (a primeira conta sempre pode), e False depois dela.
    assert client.get("/settings/").json()["allow_registration"] is True
    _registrar(client, "dono@example.com")
    assert client.get("/settings/").json()["allow_registration"] is False


def test_primeira_conta_se_cadastra_e_vira_admin_mesmo_com_cadastro_desligado(client):
    assert _registrar(client, "dono@example.com").status_code == 201
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {_token(client, 'dono@example.com')}"}).json()
    assert me["is_platform_admin"] is True


def test_primeira_conta_passa_mesmo_com_o_flag_gravado_como_falso(client, db_session):
    db_session.add(AppSettings(id=1, allow_registration=False))
    db_session.commit()
    assert _registrar(client, "dono@example.com").status_code == 201


def test_segunda_conta_e_recusada_por_padrao(client):
    assert _registrar(client, "dono@example.com").status_code == 201
    resp = _registrar(client, "intruso@example.com")
    assert resp.status_code == 403


def test_admin_liga_o_cadastro_e_a_segunda_conta_entra_sem_ser_admin(client):
    _registrar(client, "dono@example.com")
    admin = {"Authorization": f"Bearer {_token(client, 'dono@example.com')}"}
    assert client.put("/settings/", json={"allow_registration": True}, headers=admin).status_code == 200
    assert _registrar(client, "colega@example.com").status_code == 201
    me = client.get("/auth/me", headers={"Authorization": f"Bearer {_token(client, 'colega@example.com')}"}).json()
    assert me["is_platform_admin"] is False


def test_admin_desliga_de_novo_e_a_recusa_volta(client):
    _registrar(client, "dono@example.com")
    admin = {"Authorization": f"Bearer {_token(client, 'dono@example.com')}"}
    client.put("/settings/", json={"allow_registration": True}, headers=admin)
    client.put("/settings/", json={"allow_registration": False}, headers=admin)
    assert _registrar(client, "outro@example.com").status_code == 403
