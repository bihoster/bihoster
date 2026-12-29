"""Servicos que o sistema sabe instalar. A lista e fixa de proposito: o endereco da imagem nunca vem de quem esta usando
a tela. So a versao muda: e a ultima publicada no repositorio do servico, para atualizar o servico sem atualizar o portal.

Instalar pelo botao usa o mesmo acesso opcional ao Docker da atualizacao automatica. Sem ele, a tela mostra o comando."""

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, Thread

import httpx

from app.core import gateway, system_update
from app.core.config import settings


@dataclass(frozen=True)
class CatalogItem:
    slug: str
    name: str
    description: str
    icon: str
    repository: str  # "dono/nome" no GitHub; a imagem e a do mesmo nome no ghcr.io
    minimum_version: str  # usada quando nao da para consultar o GitHub
    upstream_url: str


CATALOG: dict[str, CatalogItem] = {
    item.slug: item
    for item in (
        CatalogItem("taskhoster", "task", "Quadros de tarefas com registro de quem fez o que e quando.", "view_kanban",
                    "bihoster/taskhoster", "0.3.5", "http://taskhoster:8000"),
        CatalogItem("forms", "forms", "Formulários, documentos e assinatura eletrônica.", "dynamic_form",
                    "govrntech/forms", "0.1.0", "http://forms:8000"),
    )
}

INSTALL_TIMEOUT_SECONDS = 900

# Situacao das instalacoes pedidas desde que o servidor subiu: "installing", "installed" ou "error: ..."
_state: dict[str, str] = {}
_lock = Lock()


def state_of(slug: str) -> str | None:
    return _state.get(slug)


def forget() -> None:
    _state.clear()


def configured() -> bool:
    """O portao precisa estar de pe, com o endereco do portal, para o servico instalado receber as pessoas."""
    return gateway.enabled() and bool(settings.gateway_portal_url.strip())


def can_install() -> bool:
    return configured() and system_update.is_auto_update_enabled() and system_update.auto_update_problem() is None


def latest_version(item: CatalogItem, force: bool = False) -> str:
    """A ultima versao publicada do servico, nunca menor que a minima. A publicacao so e criada depois da imagem."""

    def fetch() -> str:
        response = httpx.get(f"https://api.github.com/repos/{item.repository}/releases/latest",
                             headers={"Accept": "application/vnd.github+json"}, timeout=10.0)
        response.raise_for_status()
        match = re.fullmatch(r"v?(\d+\.\d+\.\d+)", str(response.json().get("tag_name", "")))
        if match and system_update.is_newer(match.group(1), item.minimum_version):
            return match.group(1)
        return item.minimum_version

    try:
        return system_update._cached(f"service:{item.slug}", fetch, force)
    except (httpx.HTTPError, ValueError):
        return item.minimum_version


def image(item: CatalogItem, version: str) -> str:
    return f"ghcr.io/{item.repository}:{version}"


def installed_version(item: CatalogItem) -> str | None:
    """A versao que o botao instalou. Quem instalou pelo comando, a mao, nao deixa registro aqui."""
    try:
        text = (Path(os.environ.get("DATA_DIR", "/app/data")) / "installed" / item.slug / "docker-compose.yml").read_text(encoding="utf-8")
    except OSError:
        return None
    found = re.search(r"^\s*image:\s*\S+:(\d+\.\d+\.\d+)\s*$", text, re.MULTILINE)
    return found.group(1) if found else None


def compose_text(item: CatalogItem, version: str) -> str:
    """O docker-compose do servico. Sem "ports:": o unico caminho ate ele e o portao."""
    quote = json.dumps  # texto JSON vale como texto YAML
    return f"""services:
  {item.slug}:
    image: {image(item, version)}
    environment:
      BIHOSTER_IDENTITY_KEY: {quote(gateway.identity_key(item.slug))}
      BIHOSTER_PORTAL_URL: {quote(settings.gateway_portal_url.strip().rstrip("/"))}
      TRUST_PROXY_HEADERS: "true"
    volumes:
      - {item.slug}_data:/data
    networks: [bihoster-services]
    restart: unless-stopped

volumes:
  {item.slug}_data:

networks:
  bihoster-services:
    external: true
"""


def command(item: CatalogItem, version: str) -> str:
    """O mesmo que o botao faz, para rodar a mao no servidor."""
    return (f"mkdir -p {item.slug} && cd {item.slug} && cat > docker-compose.yml <<'FIM'\n"
            f"{compose_text(item, version)}FIM\ndocker compose -p {item.slug} up -d")


def _folder(item: CatalogItem) -> Path:
    folder = Path(os.environ.get("DATA_DIR", "/app/data")) / "installed" / item.slug
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _run(item: CatalogItem, compose_file: Path) -> None:
    try:
        result = subprocess.run(["docker", "compose", "-p", item.slug, "-f", str(compose_file), "up", "-d"],
                                capture_output=True, text=True, timeout=INSTALL_TIMEOUT_SECONDS)
        error = None if result.returncode == 0 else (result.stderr or result.stdout or "o Docker recusou").strip()[-400:]
    except (OSError, subprocess.SubprocessError) as exc:
        error = str(exc)[-400:]
    _state[item.slug] = f"error: {error}" if error else "installed"


def install(item: CatalogItem, version: str) -> bool:
    """Comeca a instalacao em segundo plano (baixar a imagem pode demorar). False se ja ha uma em andamento."""
    with _lock:
        if _state.get(item.slug) == "installing":
            return False
        _state[item.slug] = "installing"
    compose_file = _folder(item) / "docker-compose.yml"
    compose_file.write_text(compose_text(item, version), encoding="utf-8")
    compose_file.chmod(0o600)  # leva a chave do servico
    Thread(target=_run, args=(item, compose_file), daemon=True).start()
    return True
