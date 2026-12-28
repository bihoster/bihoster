"""Servicos que o sistema sabe instalar. A lista e fixa de proposito: a imagem nunca vem de quem esta usando a tela.

Instalar pelo botao usa o mesmo acesso opcional ao Docker da atualizacao automatica. Sem ele, a tela mostra o comando."""

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from threading import Lock, Thread

from app.core import gateway, system_update
from app.core.config import settings


@dataclass(frozen=True)
class CatalogItem:
    slug: str
    name: str
    description: str
    icon: str
    image: str
    upstream_url: str


CATALOG: dict[str, CatalogItem] = {
    item.slug: item
    for item in (
        CatalogItem("taskhoster", "taskhoster", "Quadros de tarefas com registro de quem fez o que e quando.", "view_kanban",
                    "ghcr.io/bihoster/taskhoster:0.2.0", "http://taskhoster:8000"),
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


def compose_text(item: CatalogItem) -> str:
    """O docker-compose do servico. Sem "ports:": o unico caminho ate ele e o portao."""
    quote = json.dumps  # texto JSON vale como texto YAML
    return f"""services:
  {item.slug}:
    image: {item.image}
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


def command(item: CatalogItem) -> str:
    """O mesmo que o botao faz, para rodar a mao no servidor."""
    return (f"mkdir -p {item.slug} && cd {item.slug} && cat > docker-compose.yml <<'FIM'\n"
            f"{compose_text(item)}FIM\ndocker compose -p {item.slug} up -d")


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


def install(item: CatalogItem) -> bool:
    """Comeca a instalacao em segundo plano (baixar a imagem pode demorar). False se ja ha uma em andamento."""
    with _lock:
        if _state.get(item.slug) == "installing":
            return False
        _state[item.slug] = "installing"
    compose_file = _folder(item) / "docker-compose.yml"
    compose_file.write_text(compose_text(item), encoding="utf-8")
    compose_file.chmod(0o600)  # leva a chave do servico
    Thread(target=_run, args=(item, compose_file), daemon=True).start()
    return True
