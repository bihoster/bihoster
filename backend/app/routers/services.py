"""Servicos do portao de entrada (n8n e outros): cadastro (so o administrador da plataforma) e a lista do que cada pessoa pode abrir.

Cadastrar, editar e apagar nao e permissao delegavel: o endereco interno e uma superficie de ataque (ver
core/service_upstream.py). O acesso de cada pessoa ou grupo e por permissao (`servico.acessar`, geral ou por servico)."""

from fastapi import APIRouter, Depends, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import gateway, service_access, service_catalog
from app.core.access_engine import effective_access
from app.core.audit import log_action
from app.core.config import settings
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.service_upstream import check_slug, check_upstream_url
from app.core.workspace_deps import require_platform_admin
from app.models.service import Service, ServiceGrant
from app.models.user import User
from app.routers.auth import get_current_user
from app.routers.settings import _delete_upload_if_exists, _save_upload
from app.schemas.service import CatalogOut, ServiceCreate, ServiceMineOut, ServiceOption, ServiceOut, ServiceUpdate

router = APIRouter(prefix="/services", tags=["services"])


def public_url(slug: str) -> str | None:
    """Endereco publico do servico, ou nada se o dominio-base do portao nao foi configurado."""
    domain = settings.gateway_base_domain.strip().strip(".")
    return f"https://{slug}.{domain}" if domain else None


def _admin_out(service: Service) -> ServiceOut:
    return ServiceOut(
        id=service.id,
        name=service.name,
        slug=service.slug,
        upstream_url=service.upstream_url,
        description=service.description,
        icon=service.icon,
        image_url=service.image_url,
        open_in_new_tab=service.open_in_new_tab is not False,
        enabled=service.enabled is not False,
        public_paths=gateway.public_paths_of(service),
        url=public_url(service.slug),
        created_at=service.created_at,
    )


def _mine_out(service: Service) -> ServiceMineOut:
    return ServiceMineOut(
        id=service.id,
        name=service.name,
        slug=service.slug,
        description=service.description,
        icon=service.icon,
        image_url=service.image_url,
        open_in_new_tab=service.open_in_new_tab is not False,
        url=public_url(service.slug),
    )


def _unprocessable(error: ValueError) -> HTTPException:
    return HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(error))


@router.get("/mine", response_model=list[ServiceMineOut])
def my_services(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Os servicos ligados que a pessoa pode abrir. Nunca devolve o endereco interno."""
    return [_mine_out(service) for service in service_access.services_the_user_can_open(db, current_user.id)]


@router.get("/options", response_model=list[ServiceOption])
def service_options(
    search: str = Query("", max_length=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Servicos para escolher ao dar acesso (nome e endereco, nunca o endereco interno). Para quem pode mudar os acessos de
    servico: o administrador ou quem tem `permissoes.editar`; a lista completa do cadastro continua so do administrador."""
    if not service_access.can_manage(effective_access(db, current_user.id)):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Voce nao pode mudar os acessos dos servicos")
    like = "%" + search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    query = db.query(Service).filter(Service.name.ilike(like, escape="\\")).order_by(Service.name).limit(20)
    return [ServiceOption(id=s.id, name=s.name, slug=s.slug) for s in query.all()]


def _catalog_out(db: Session, item: service_catalog.CatalogItem) -> CatalogOut:
    configured = service_catalog.configured()
    state = service_catalog.state_of(item.slug)
    version = service_catalog.latest_version(item)
    installed = service_catalog.installed_version(item)
    return CatalogOut(
        slug=item.slug,
        name=item.name,
        description=item.description,
        icon=item.icon,
        registered=db.query(Service).filter(Service.slug == item.slug).first() is not None,
        configured=configured,
        can_install=service_catalog.can_install(),
        installing=state == "installing",
        error=state.removeprefix("error: ") if state and state.startswith("error: ") else None,
        # O comando leva a chave do servico: so o administrador da plataforma chega nesta rota
        command=service_catalog.command(item, version) if configured else None,
        version=version,
        installed_version=installed,
        update_available=installed is not None and installed != version,
    )


@router.get("/catalog", response_model=list[CatalogOut])
def catalog(db: Session = Depends(get_db), _=Depends(require_platform_admin)):
    return [_catalog_out(db, item) for item in service_catalog.CATALOG.values()]


@router.post("/catalog/{slug}/install", response_model=CatalogOut, status_code=status.HTTP_202_ACCEPTED)
@limiter.limit("10/minute")
def install_service(
    request: Request,
    slug: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    item = service_catalog.CATALOG.get(slug)
    if item is None:
        raise HTTPException(status_code=404, detail="Servico nao encontrado")
    if not service_catalog.can_install():
        raise HTTPException(status_code=403, detail="Instalar pelo botao exige o portao configurado e o acesso ao Docker")
    existing = db.query(Service).filter(Service.slug == item.slug).first()
    if existing is not None and existing.upstream_url != item.upstream_url:
        raise HTTPException(status_code=409, detail="Ja existe outro servico com esse endereco")
    # Na hora de instalar a versao e consultada de novo, sem o cache
    version = service_catalog.latest_version(item, force=True)
    if not service_catalog.install(item, version):
        raise HTTPException(status_code=409, detail="Este servico ja esta sendo instalado")
    if existing is None:
        db.add(Service(name=item.name, slug=item.slug, upstream_url=item.upstream_url, description=item.description,
                       icon=item.icon, open_in_new_tab=True, enabled=True, created_by=current_user.id))
        db.commit()
    log_action(db, "service_install", "service", user_id=current_user.id, details=f"{item.slug} ({service_catalog.image(item, version)})")
    return _catalog_out(db, item)


@router.get("/", response_model=list[ServiceOut])
def list_services(db: Session = Depends(get_db), _=Depends(require_platform_admin)):
    return [_admin_out(service) for service in db.query(Service).order_by(Service.name).all()]


@router.post("/", response_model=ServiceOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
def create_service(
    request: Request,
    data: ServiceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    try:
        slug = check_slug(data.slug)
        upstream_url = check_upstream_url(data.upstream_url)
        public_paths = gateway.normalize_public_paths(data.public_paths)
    except ValueError as error:
        raise _unprocessable(error)
    if db.query(Service).filter(Service.slug == slug).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ja existe um servico com esse nome de subdominio")
    service = Service(
        name=data.name,
        slug=slug,
        upstream_url=upstream_url,
        description=data.description,
        icon=data.icon,
        open_in_new_tab=data.open_in_new_tab,
        enabled=data.enabled,
        public_paths="\n".join(public_paths) or None,
        created_by=current_user.id,
    )
    db.add(service)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Ja existe um servico com esse nome de subdominio")
    db.refresh(service)
    log_action(db, "service_create", "service", user_id=current_user.id, entity_id=service.id, details=service.slug)
    return _admin_out(service)


@router.put("/{service_id}", response_model=ServiceOut)
@limiter.limit("30/minute")
def update_service(
    request: Request,
    service_id: int,
    data: ServiceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Servico nao encontrado")
    changes = data.model_dump(exclude_unset=True)
    if "upstream_url" in changes:
        if changes["upstream_url"] is None:
            raise HTTPException(status_code=422, detail="O endereco interno nao pode ficar vazio")
        try:
            changes["upstream_url"] = check_upstream_url(changes["upstream_url"])
        except ValueError as error:
            raise _unprocessable(error)
    if "name" in changes and changes["name"] is None:
        raise HTTPException(status_code=422, detail="O nome nao pode ficar vazio")
    # Nulo nestes dois campos seria lido como "ligado" e "nova aba": religaria um servico desligado sem passar pela trava
    for field in ("enabled", "open_in_new_tab"):
        if field in changes and changes[field] is None:
            raise HTTPException(status_code=422, detail="Informe verdadeiro ou falso")
    if "public_paths" in changes:
        try:
            normalized = gateway.normalize_public_paths(changes.pop("public_paths"))
        except ValueError as error:
            raise _unprocessable(error)
        changes["public_paths"] = "\n".join(normalized) or None
    upstream_changed = "upstream_url" in changes and changes["upstream_url"] != service.upstream_url
    disabling = changes.get("enabled") is False and service.enabled is not False
    for field, value in changes.items():
        setattr(service, field, value)
    db.commit()
    db.refresh(service)
    if disabling or upstream_changed:
        # Desligar ou apontar para outro lugar corta as sessoes abertas na hora
        gateway.revoke_sessions(db, service_id=service.id)
    detail = service.slug + (" (endereco interno alterado)" if upstream_changed else "")
    log_action(db, "service_update", "service", user_id=current_user.id, entity_id=service.id, details=detail)
    return _admin_out(service)


@router.delete("/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("30/minute")
def delete_service(
    request: Request,
    service_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Servico nao encontrado")
    slug = service.slug
    image_url = service.image_url
    db.query(ServiceGrant).filter(ServiceGrant.service_id == service_id).delete(synchronize_session=False)
    gateway.delete_for_service(db, service_id)
    db.delete(service)
    db.commit()
    _delete_upload_if_exists(image_url)
    log_action(db, "service_delete", "service", user_id=current_user.id, entity_id=service_id, details=slug)


def _set_image(db: Session, service_id: int, user_id: int, file: UploadFile | None) -> ServiceOut:
    service = db.get(Service, service_id)
    if service is None:
        raise HTTPException(status_code=404, detail="Servico nao encontrado")
    old_url = service.image_url
    service.image_url = _save_upload(file) if file else None
    db.commit()
    db.refresh(service)
    _delete_upload_if_exists(old_url)
    log_action(db, "service_update", "service", user_id=user_id, entity_id=service.id, details=f"{service.slug} (imagem)")
    return _admin_out(service)


@router.post("/{service_id}/image", response_model=ServiceOut)
@limiter.limit("30/minute")
def upload_service_image(
    request: Request,
    service_id: int,
    file: UploadFile,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    return _set_image(db, service_id, current_user.id, file)


@router.delete("/{service_id}/image", response_model=ServiceOut)
@limiter.limit("30/minute")
def remove_service_image(
    request: Request,
    service_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    return _set_image(db, service_id, current_user.id, None)
