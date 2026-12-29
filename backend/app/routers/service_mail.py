"""Envio de e-mail para os servicos que o proprio sistema instala (o task). O SMTP e a senha nunca saem do portal.

O servico nao tem conta de pessoa: assina o pedido com a chave que o portao ja deu a ele. Como a rota e publica, ela
so aceita servico da lista fixa, cadastrado e ligado, e so entrega a quem tem conta ativa no portal, com limite de
quantidade: um servico comprometido nao consegue mandar e-mail para fora em nome da empresa."""

import base64
import hashlib
import hmac
import html as html_lib
import logging
import re
import time
from collections import deque
from threading import Lock

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr, Field, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import gateway, service_catalog
from app.core.audit import log_action
from app.core.database import get_db
from app.core.email_sender import Attachment, EmailError, load_smtp_config, send_email
from app.models.service import Service
from app.models.settings import AppSettings
from app.models.user import User
from app.routers import settings as settings_router

router = APIRouter(prefix="/service-mail", tags=["service-mail"])
logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 300_000
MAX_SKEW_SECONDS = 300
# (quantidade, janela em segundos) por servico
LIMITS = ((120, 60), (1000, 3600))
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}

_sent: dict[str, deque] = {}
_lock = Lock()


def forget() -> None:
    """Zera a contagem de envios (usado nos testes)."""
    _sent.clear()


class MailIn(BaseModel):
    to: EmailStr
    subject: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=20_000)
    html: str | None = Field(default=None, max_length=200_000)


def sign(slug: str, timestamp: str, body: bytes) -> str:
    """O "mail." na frente impede que esta assinatura valha como a de identidade, e vice-versa."""
    message = f"mail.{slug}.{timestamp}.".encode() + body
    digest = hmac.new(gateway.identity_key(slug).encode(), message, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


async def _raw_body(request: Request) -> bytes:
    length = request.headers.get("content-length", "")
    if not length.isdigit() or int(length) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="Pedido grande demais")
    return await request.body()


def _service(slug: str, request: Request, body: bytes = Depends(_raw_body), db: Session = Depends(get_db)) -> tuple[str, bytes]:
    refused = HTTPException(status_code=403, detail="Pedido recusado")
    # Sem o segredo do portao a chave seria adivinhavel
    if not gateway.enabled() or slug not in service_catalog.CATALOG:
        raise refused
    timestamp = request.headers.get("x-bh-timestamp", "")
    signature = request.headers.get("x-bh-signature", "")
    if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > MAX_SKEW_SECONDS:
        raise refused
    if not hmac.compare_digest(signature.encode(), sign(slug, timestamp, body).encode()):
        raise refused
    service = db.query(Service).filter(Service.slug == slug).first()
    if service is None or service.enabled is False:
        raise refused
    return slug, body


def _count(slug: str) -> None:
    now = time.monotonic()
    with _lock:
        sent = _sent.setdefault(slug, deque())
        while sent and now - sent[0] > max(window for _, window in LIMITS):
            sent.popleft()
        for amount, window in LIMITS:
            if sum(1 for moment in sent if now - moment <= window) >= amount:
                raise HTTPException(status_code=429, detail="Muitos e-mails seguidos. Espere alguns minutos.")
        sent.append(now)


def _logo(row: AppSettings) -> Attachment | None:
    """O logo dos e-mails do portal (ou o da marca), embutido na mensagem."""
    url = row.email_logo_url or row.logo_url or ""
    if not url.startswith("/static/uploads/"):
        return None
    path = settings_router.UPLOAD_DIR / url.removeprefix("/static/uploads/")
    mimetype = LOGO_TYPES.get(path.suffix.lower())
    if not mimetype or not path.is_file():
        return None
    return Attachment(filename=f"logo{path.suffix}", data=path.read_bytes(), mimetype=mimetype, inline_cid="logo")


@router.post("/{slug}/status")
def status(service: tuple = Depends(_service), db: Session = Depends(get_db)):
    """Se o portal ja consegue enviar. Nao devolve servidor, usuario nem senha."""
    row = db.query(AppSettings).filter(AppSettings.id == 1).first()
    return {"configured": load_smtp_config(row) is not None}


@router.post("/{slug}", status_code=204)
def send(service: tuple = Depends(_service), db: Session = Depends(get_db)):
    slug, body = service
    try:
        data = MailIn.model_validate_json(body)
    except ValidationError:
        raise HTTPException(status_code=422, detail="Mensagem incompleta ou grande demais")
    _count(slug)
    person = db.query(User).filter(func.lower(User.email) == data.to.lower()).first()
    if person is None or person.is_blocked:
        raise HTTPException(status_code=403, detail="Só dá para enviar a quem tem conta ativa no portal")
    row = db.query(AppSettings).filter(AppSettings.id == 1).first()
    config = load_smtp_config(row)
    if config is None:
        raise HTTPException(status_code=409, detail="O envio de e-mail ainda não foi configurado no portal")

    page, attachments = data.html, []
    if page and "cid:logo" in page:
        logo = _logo(row)
        if logo:
            attachments.append(logo)
        else:
            name = html_lib.escape((row.company_name or "").strip() or "Portal")
            page = re.sub(r"<img\b[^>]*cid:logo[^>]*>", lambda _: f"<strong>{name}</strong>", page)
    try:
        send_email(config, [person.email], data.subject, data.text, attachments, page)
    except EmailError as error:
        logger.warning("E-mail de servico nao enviado: %s", type(error).__name__)
        raise HTTPException(status_code=502, detail=str(error))
    # Sem o destinatario: o registro so diz qual servico enviou
    log_action(db, "service_mail", "service", details=slug)
