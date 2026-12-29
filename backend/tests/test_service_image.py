"""Imagem de cada servico. Nada sai para a internet e os arquivos vao para uma pasta temporaria."""

import pytest

from app.routers import settings as settings_router
from tests.test_service_catalog import _entrar

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


@pytest.fixture(autouse=True)
def pasta(monkeypatch, tmp_path):
    monkeypatch.setattr(settings_router, "UPLOAD_DIR", tmp_path)
    return tmp_path


def _criar(client, headers):
    body = {"name": "n8n", "slug": "n8n", "upstream_url": "http://n8n:5678"}
    return client.post("/services/", json=body, headers=headers).json()


def test_enviar_trocar_e_remover_a_imagem_do_servico(client, pasta):
    admin = _entrar(client, "admin@example.com")
    service = _criar(client, admin)
    assert service["image_url"] is None
    url = f"/services/{service['id']}/image"

    first = client.post(url, files={"file": ("a.png", PNG, "image/png")}, headers=admin).json()["image_url"]
    second = client.post(url, files={"file": ("b.png", PNG, "image/png")}, headers=admin).json()["image_url"]
    assert first != second and len(list(pasta.iterdir())) == 1
    assert client.get("/services/mine", headers=admin).json()[0]["image_url"] == second

    assert client.delete(url, headers=admin).json()["image_url"] is None
    assert list(pasta.iterdir()) == []


def test_svg_e_quem_nao_e_administrador_sao_recusados(client, pasta):
    admin = _entrar(client, "admin@example.com")
    other = _entrar(client, "carla@example.com")
    url = f"/services/{_criar(client, admin)['id']}/image"

    assert client.post(url, files={"file": ("a.svg", b"<svg/>", "image/svg+xml")}, headers=admin).status_code == 400
    assert client.post(url, files={"file": ("a.png", PNG, "image/png")}, headers=other).status_code == 403
    assert list(pasta.iterdir()) == []


def test_apagar_o_servico_apaga_a_imagem(client, pasta):
    admin = _entrar(client, "admin@example.com")
    service = _criar(client, admin)
    client.post(f"/services/{service['id']}/image", files={"file": ("a.png", PNG, "image/png")}, headers=admin)
    client.delete(f"/services/{service['id']}", headers=admin)
    assert list(pasta.iterdir()) == []


@pytest.mark.parametrize("name", ["pagina.html", "desenho.svg", "sem-extensao"])
def test_extensao_gravada_vem_do_tipo_e_nao_do_nome(client, pasta, name):
    admin = _entrar(client, "admin@example.com")
    url = f"/services/{_criar(client, admin)['id']}/image"
    saved = client.post(url, files={"file": (name, PNG, "image/png")}, headers=admin).json()["image_url"]
    assert saved.endswith(".png")
