from fastapi import Request
from slowapi import Limiter
from slowapi.util import get_remote_address

from app.core.config import settings


def forwarded_client_ip(header: str, hops: int = 1) -> str | None:
    """O IP de quem falou com o proxy confiavel: a entrada contada do FIM do X-Forwarded-For (cada proxy acrescenta no fim). O que
    vem antes foi escrito pelo cliente e pode ser forjado. None quando a lista tem menos entradas que `hops`."""
    parts = [part.strip() for part in header.split(",") if part.strip()]
    hops = max(1, hops)
    return parts[-hops] if len(parts) >= hops else None


def client_key(request: Request) -> str:
    """Chave do limite de taxa: o IP de quem chamou. Atras do nginx do frontend toda requisicao chega do mesmo IP (o do nginx),
    e o limite viraria um balde unico para todo mundo. Com TRUST_PROXY_HEADERS=true o IP real vem do X-Forwarded-For; sem isso
    (backend exposto direto) o header e ignorado, porque qualquer cliente poderia forja-lo para fugir do limite.

    O proxy confiavel ACRESCENTA o IP de quem falou com ele no fim da lista ($proxy_add_x_forwarded_for), e o cliente pode
    mandar entradas falsas no comeco. Por isso vale a entrada contada do fim (TRUSTED_PROXY_HOPS), nunca a primeira."""
    if settings.trust_proxy_headers:
        ip = forwarded_client_ip(request.headers.get("x-forwarded-for", ""), settings.trusted_proxy_hops)
        if ip:
            return ip
    return get_remote_address(request)


limiter = Limiter(key_func=client_key, default_limits=["100/minute"])
