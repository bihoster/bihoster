"""Instalar um servico do catalogo: so o administrador da plataforma, so o que esta na lista. Nada chama o Docker de verdade."""

import subprocess

import pytest

from app.core import service_catalog, system_update
from app.core.config import settings
from app.models.audit_log import AuditLog
from app.models.service import Service
from tests.test_services_api import _entrar


class _Thread:
    def __init__(self, target, args, daemon):
        self.target, self.args = target, args

    def start(self):
        self.target(*self.args)


@pytest.fixture
def docker(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setattr(settings, "gateway_shared_secret", "segredo-de-teste-bem-longo-0123456789")
    monkeypatch.setattr(settings, "gateway_base_domain", "app.exemplo.com")
    monkeypatch.setattr(settings, "gateway_portal_url", "https://bi.exemplo.com/")
    monkeypatch.setattr(system_update, "is_auto_update_enabled", lambda: True)
    monkeypatch.setattr(system_update, "auto_update_problem", lambda: None)
    monkeypatch.setattr(service_catalog, "Thread", _Thread)

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(service_catalog.subprocess, "run", run)
    service_catalog.forget()
    # Nada vai ao GitHub de verdade
    monkeypatch.setattr(service_catalog, "latest_version", lambda item, force=False: "9.1.0")
    yield calls
    service_catalog.forget()


def test_instala_cadastra_e_audita(client, db_session, docker, tmp_path):
    admin = _entrar(client, "admin@example.com")
    assert client.post("/services/catalog/taskhoster/install", headers=admin).status_code == 202
    assert docker[0][:4] == ["docker", "compose", "-p", "taskhoster"]
    compose = (tmp_path / "installed" / "taskhoster" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "ports:" not in compose and "segredo-de-teste" not in compose
    assert "ghcr.io/bihoster/taskhoster:9.1.0" in compose and '"https://bi.exemplo.com"' in compose
    assert db_session.query(Service).filter(Service.slug == "taskhoster").one().upstream_url == "http://taskhoster:8000"
    assert db_session.query(AuditLog).filter(AuditLog.action == "service_install").count() == 1
    assert client.get("/services/catalog", headers=admin).json()[0]["registered"] is True


def test_so_o_administrador_e_so_o_que_esta_na_lista(client, docker):
    admin = _entrar(client, "admin@example.com")
    ana = _entrar(client, "ana@example.com")
    assert client.get("/services/catalog", headers=ana).status_code == 403
    assert client.post("/services/catalog/taskhoster/install", headers=ana).status_code == 403
    assert client.post("/services/catalog/n8n/install", headers=admin).status_code == 404
    assert docker == []


def test_sem_acesso_ao_docker_so_mostra_o_comando(client, docker, monkeypatch):
    admin = _entrar(client, "admin@example.com")
    monkeypatch.setattr(system_update, "is_auto_update_enabled", lambda: False)
    assert client.post("/services/catalog/taskhoster/install", headers=admin).status_code == 403
    item = client.get("/services/catalog", headers=admin).json()[0]
    assert item["can_install"] is False and "docker compose -p taskhoster up -d" in item["command"]
    assert docker == []


def test_erro_do_docker_aparece_na_tela(client, docker, monkeypatch):
    admin = _entrar(client, "admin@example.com")
    monkeypatch.setattr(service_catalog.subprocess, "run",
                        lambda args, **kwargs: subprocess.CompletedProcess(args, 1, "", "pull access denied"))
    client.post("/services/catalog/taskhoster/install", headers=admin)
    assert client.get("/services/catalog", headers=admin).json()[0]["error"] == "pull access denied"


def test_versao_nova_do_servico_aparece_para_atualizar(client, docker, monkeypatch):
    admin = _entrar(client, "admin@example.com")
    client.post("/services/catalog/taskhoster/install", headers=admin)
    item = client.get("/services/catalog", headers=admin).json()[0]
    assert (item["installed_version"], item["update_available"]) == ("9.1.0", False)
    monkeypatch.setattr(service_catalog, "latest_version", lambda found, force=False: "9.2.0")
    item = client.get("/services/catalog", headers=admin).json()[0]
    assert (item["version"], item["installed_version"], item["update_available"]) == ("9.2.0", "9.1.0", True)


@pytest.mark.parametrize("tag, expected", [("v99.0.0", "99.0.0"), ("v0.0.1", None), ("qualquer; rm -rf", None)])
def test_so_aceita_versao_bem_formada_e_mais_nova_que_a_minima(monkeypatch, tag, expected):
    import httpx

    item = service_catalog.CATALOG["taskhoster"]
    monkeypatch.setattr(service_catalog.httpx, "get",
                        lambda url, **kwargs: httpx.Response(200, json={"tag_name": tag}, request=httpx.Request("GET", url)))
    assert service_catalog.latest_version(item, force=True) == (expected or item.minimum_version)
    system_update.clear_release_cache()


def test_forms_entra_pelo_catalogo(client, db_session, docker, tmp_path):
    admin = _entrar(client, "admin@example.com")
    assert client.post("/services/catalog/forms/install", headers=admin).status_code == 202
    compose = (tmp_path / "installed" / "forms" / "docker-compose.yml").read_text(encoding="utf-8")
    assert "ghcr.io/govrntech/forms:9.1.0" in compose and "forms_data:/data" in compose
    assert db_session.query(Service).filter(Service.slug == "forms").one().upstream_url == "http://forms:8000"
