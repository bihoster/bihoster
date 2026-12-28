"""Cadastro fechado por padrao: so a primeira conta (a do administrador) nasce sem convite do sistema; depois, quem quiser
abrir o cadastro liga em Administracao. SETUP_TOKEN, quando definido, protege a primeira conta."""

import pytest

from app.core.config import settings
from app.models.settings import AppSettings
from app.models.user import User

pytestmark = pytest.mark.cadastro_padrao_real

SENHA = "SenhaForte123"


def _registrar(client, email: str, **extra):
    return client.post("/auth/register", json={"name": "Pessoa", "email": email, "password": SENHA, **extra})


def test_modelo_nasce_fechado(db_session):
    linha = AppSettings(id=1)
    db_session.add(linha)
    db_session.commit()
    db_session.refresh(linha)
    assert linha.allow_registration is False


def test_primeira_conta_cria_mesmo_fechado_e_vira_admin(client):
    resp = _registrar(client, "dono@teste.com")
    assert resp.status_code == 201
    assert resp.json()["is_platform_admin"] is True


def test_segunda_conta_e_recusada_com_cadastro_fechado(client, db_session):
    assert _registrar(client, "dono@teste.com").status_code == 201
    resp = _registrar(client, "intruso@teste.com")
    assert resp.status_code == 403
    assert db_session.query(User).count() == 1


def test_admin_abre_o_cadastro_e_a_segunda_conta_entra_sem_ser_admin(client, db_session):
    _registrar(client, "dono@teste.com")
    db_session.query(AppSettings).filter(AppSettings.id == 1).first().allow_registration = True
    db_session.commit()
    resp = _registrar(client, "outra@teste.com")
    assert resp.status_code == 201
    assert resp.json()["is_platform_admin"] is False


def test_instalacao_existente_com_cadastro_aberto_continua_aberta(client, db_session, make_user):
    make_user("antigo@teste.com")
    db_session.add(AppSettings(id=1, allow_registration=True))
    db_session.commit()
    assert _registrar(client, "novo@teste.com").status_code == 201


def test_instalacao_existente_com_cadastro_fechado_continua_fechada(client, db_session, make_user):
    make_user("antigo@teste.com")
    db_session.add(AppSettings(id=1, allow_registration=False))
    db_session.commit()
    assert _registrar(client, "novo@teste.com").status_code == 403


def test_settings_publico_mostra_cadastro_aberto_so_enquanto_nao_ha_conta(client):
    assert client.get("/settings/").json()["allow_registration"] is True
    _registrar(client, "dono@teste.com")
    assert client.get("/settings/").json()["allow_registration"] is False


def test_setup_token_exigido_na_primeira_conta(client, db_session, monkeypatch):
    monkeypatch.setattr(settings, "setup_token", "codigo-secreto")
    assert client.get("/settings/").json()["setup_token_required"] is True
    assert _registrar(client, "dono@teste.com").status_code == 403
    assert _registrar(client, "dono@teste.com", setup_token="errado").status_code == 403
    assert db_session.query(User).count() == 0
    assert _registrar(client, "dono@teste.com", setup_token="codigo-secreto").status_code == 201


def test_setup_token_nao_afeta_contas_seguintes_com_cadastro_aberto(client, db_session, monkeypatch):
    _registrar(client, "dono@teste.com")
    monkeypatch.setattr(settings, "setup_token", "codigo-secreto")
    db_session.query(AppSettings).filter(AppSettings.id == 1).first().allow_registration = True
    db_session.commit()
    assert _registrar(client, "outra@teste.com").status_code == 201
    assert client.get("/settings/").json()["setup_token_required"] is False


def test_instalacao_antiga_com_contas_e_sem_linha_de_configuracao_nasce_aberta(client, db_session, make_user):
    # Antes desta versao o cadastro era livre; uma instalacao que nunca abriu as configuracoes nao pode fechar sozinha.
    make_user("antigo@teste.com")
    assert db_session.query(AppSettings).count() == 0
    assert client.get("/settings/").json()["allow_registration"] is True
    assert _registrar(client, "novo@teste.com").status_code == 201


def test_instalacao_antiga_sem_linha_tambem_abre_pelo_proprio_registro(client, db_session, make_user):
    make_user("antigo@teste.com")
    assert _registrar(client, "novo@teste.com").status_code == 201


def _criadores():
    from app.core import ai_options
    from app.routers import email_settings, email_templates

    return [ai_options.get_settings_row, email_settings._get_or_create_settings, email_templates._settings_row]


@pytest.mark.parametrize("indice", [0, 1, 2])
def test_instalacao_antiga_continua_aberta_se_e_a_rota_de_ia_ou_email_que_cria_a_linha(db_session, make_user, indice):
    # Estas rotas criam a linha de configuracoes antes de alguem abrir /settings/: ela tem que nascer aberta.
    make_user("antigo@teste.com")
    assert db_session.query(AppSettings).count() == 0
    assert _criadores()[indice](db_session).allow_registration is True


@pytest.mark.parametrize("indice", [0, 1, 2])
def test_instalacao_nova_a_linha_criada_por_ia_ou_email_nasce_fechada(db_session, indice):
    assert _criadores()[indice](db_session).allow_registration is False
