from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core import powerbi
from app.core.access_engine import effective_access
from app.core.audit import log_view_once
from app.core.database import get_db
from app.core.root_collection import ROOT_KEY
from app.core.workspace_catalog import Scope, ensure_datasets_for_reports, list_items, scope_of_user
from app.core.workspace_deps import get_effective_roles_map, is_platform_admin
from app.models.audit_log import AuditLog
from app.models.catalog_sync import PbiDataset
from app.models.favorite import Favorite
from app.models.powerbi_connection import PowerBIConnection
from app.models.report import Report
from app.models.report_grant import ReportCollection, ReportGrant
from app.models.user import User
from app.models.workspace import Workspace
from app.routers import powerbi as embed_router
from app.routers.auth import get_current_user
from app.routers.workspace_catalog import ItemRow
from app.schemas.home import HomeReportEntry

router = APIRouter(prefix="/home", tags=["home"])

# Quantos relatorios cada aba de destaque mostra (Recentes e Recomendado)
HOME_LIMIT = 12
# Quantas linhas ler antes de filtrar acesso; folga pra descartar relatorios apagados ou sem acesso
CANDIDATES = 200
# Janela em que as aberturas contam para o Recomendado
RECOMMENDED_DAYS = 30


def _to_entry(report: Report, folder: Workspace, pending: bool, can_open: bool) -> HomeReportEntry:
    return HomeReportEntry(
        id=report.id,
        name=report.name,
        collection_id=folder.id,
        # A Raiz e interna: o nome dela nunca aparece na tela. O de uma coleção que a pessoa nao abre, tambem nao
        collection_name="" if folder.system_key or not can_open else folder.name,
        collection_icon=folder.icon,
        collection_color=folder.color,
        thumbnail_url=report.thumbnail_url,
        display_type=report.display_type,
        pending=pending,
        can_open=can_open,
    )


def _set_actions(entries: list[tuple[HomeReportEntry, Report]], db: Session, access, links: dict[int, list[int]]):
    """Preenche o modelo de cada relatorio e o que a pessoa pode fazer nele."""
    if ensure_datasets_for_reports(db):
        db.commit()
    datasets = {(d.connection_id, d.pbi_workspace_id, d.pbi_dataset_id): d for d in db.query(PbiDataset).all()}
    for entry, report in entries:
        keys = access.report_keys(report.id, report.collection_id, links.get(report.id, []))
        entry.can_share = access.is_admin or access.has_global("permissoes.editar") or "relatorio.compartilhar" in keys
        entry.can_folders = access.is_admin or "relatorio.editar" in keys
        dataset = datasets.get((report.powerbi_connection_id, report.pbi_workspace_id, report.pbi_dataset_id))
        if dataset is None:
            continue
        of_model = access.dataset_keys(dataset.id)
        entry.dataset_id = dataset.id
        entry.dataset_name = dataset.name
        entry.can_security = access.is_admin or "modelo.seguranca" in of_model
        entry.can_refresh = access.is_admin or "modelo.atualizar" in of_model
        entry.can_history = access.is_admin or "modelo.historico" in of_model


def _identity(report: Report):
    """O relatorio do Power BI por tras do cadastro: o mesmo relatorio cadastrado em varias colecoes tem a mesma identidade.
    Sem os dois ids do Power BI, o cadastro vale por si so."""
    if report.pbi_workspace_id and report.pbi_report_id:
        return (report.powerbi_connection_id, report.pbi_workspace_id.strip(), report.pbi_report_id.strip())
    return ("sozinho", report.id)


class _Visible:
    """Os relatorios que a pessoa ve, com o que e preciso para mostrar cada relatorio do Power BI uma vez so."""

    def __init__(self, entries: dict[int, HomeReportEntry], canonical: dict[int, int]):
        # Um cadastro por relatorio visivel (o escolhido para representar o grupo)
        self.entries = entries
        # Para cada cadastro visivel, o id do que o representa
        self.canonical = canonical

    def unique(self) -> list[HomeReportEntry]:
        return list(self.entries.values())

    def represent(self, report_id) -> int | None:
        """O id que aparece na tela para um cadastro aberto, ou None se a pessoa nao ve esse cadastro."""
        if not str(report_id).isdigit():
            return None
        return self.canonical.get(int(report_id))


def _accessible_reports(db: Session, user_id: int, with_catalog: bool = False) -> _Visible:
    """Os relatorios que a pessoa ve, pelo acesso as colecoes: os das colecoes que ela acessa e os que aparecem em uma
    coleção dela por vinculo (um relatorio em varias coleções entra uma vez). Relatorio dado direto, sem a colecao, fica fora
    daqui e continua na aba Compartilhados. O administrador ve tambem os importados, que ficam na Raiz.

    O mesmo relatorio do Power BI cadastrado em varias colecoes aparece uma vez so. Quem o representa e o cadastro que a
    pessoa favoritou, se houver, senao o mais antigo que esta numa coleção; abrir um cadastro de qualquer coleção vale para o grupo todo.

    Com `with_catalog`, quem tem o catalogo de relatorios recebe tambem os que nao pode abrir (`can_open` falso), para
    administrar o acesso deles."""
    workspace_ids = set(get_effective_roles_map(db, user_id))
    admin = is_platform_admin(db, user_id)
    # O modelo de cada relatorio precisa existir antes: o nivel dado no relatorio vale nele
    if ensure_datasets_for_reports(db):
        db.commit()
    access = effective_access(db, user_id)
    whole_catalog = with_catalog and not admin and access.has_global("relatorio.catalogo")
    root_id = None
    if admin or whole_catalog:
        root_id = db.query(Workspace.id).filter(Workspace.system_key == ROOT_KEY).scalar()
        if admin and root_id is not None:
            workspace_ids.add(root_id)
    if not workspace_ids and not whole_catalog:
        return _Visible({}, {})

    # Para cada relatorio vinculado, a primeira coleção vinculada que a pessoa acessa
    linked_folder: dict[int, int] = {}
    links = (
        db.query(ReportCollection.report_id, ReportCollection.collection_id)
        .filter(ReportCollection.collection_id.in_(workspace_ids))
        .order_by(ReportCollection.id)
        .all()
    )
    for report_id, collection_id in links:
        linked_folder.setdefault(report_id, collection_id)

    query = db.query(Report)
    if not whole_catalog:
        query = query.filter((Report.collection_id.in_(workspace_ids)) | (Report.id.in_(list(linked_folder) or [-1])))
    reports = query.order_by(Report.name, Report.id).all()
    openable = {
        r.id
        for r in reports
        if r.collection_id in workspace_ids
        or r.id in linked_folder
        or (whole_catalog and access.has_in_report("relatorio.ver", r.id, r.collection_id))
    }
    # A coleção por onde o relatorio se abre: a dele ou, se ela nao ve essa (ou e a Raiz), a primeira vinculada
    folder_of = {
        r.id: r.collection_id if r.collection_id in workspace_ids and r.collection_id != root_id else linked_folder.get(r.id, r.collection_id)
        for r in reports
    }
    folder_ids = set(folder_of.values())
    folders = {w.id: w for w in db.query(Workspace).filter(Workspace.id.in_(folder_ids or {-1})).all()}
    favorite_ids = {
        row[0] for row in db.query(Favorite.report_id).filter(Favorite.user_id == user_id).all()
    }

    # Importado que ainda nao recebeu acesso nenhum: continua so na Raiz e sem permissao propria
    in_root = [r.id for r in reports if r.collection_id == root_id and r.id not in linked_folder]
    granted = {row[0] for row in db.query(ReportGrant.report_id).filter(ReportGrant.report_id.in_(in_root or [-1])).distinct()}
    pending_ids = set(in_root) - granted

    # Agrupa os cadastros do mesmo relatorio do Power BI e escolhe quem representa cada grupo
    groups: dict[object, list[Report]] = {}
    for report in reports:
        groups.setdefault(_identity(report), []).append(report)

    shown: list[tuple[HomeReportEntry, Report]] = []
    entries: dict[int, HomeReportEntry] = {}
    canonical: dict[int, int] = {}
    for members in groups.values():
        chosen = next((r for r in members if r.id in favorite_ids and r.id in openable), None) or min(members, key=lambda r: (r.id not in openable, folder_of[r.id] == root_id, r.id))
        folder = folders.get(folder_of[chosen.id])
        if folder is None:
            continue
        entry = _to_entry(chosen, folder, chosen.id in pending_ids, chosen.id in openable)
        entry.in_root = chosen.collection_id == root_id and chosen.id not in linked_folder
        entry.missing = chosen.sync_missing_at is not None
        entries[chosen.id] = entry
        shown.append((entry, chosen))
        for member in members:
            canonical[member.id] = chosen.id

    _set_actions(shown, db, access, {report_id: [folder] for report_id, folder in linked_folder.items()})

    # Mantem a ordem de nome da consulta
    ordered = {r.id: entries[r.id] for r in reports if r.id in entries}
    return _Visible(ordered, canonical)


@router.post("/collections/{workspace_id}/view", status_code=204)
def record_collection_view(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    workspace = db.query(Workspace).get(workspace_id)
    if not workspace:
        raise HTTPException(status_code=404, detail="Colecao nao encontrada")

    roles_by_workspace = get_effective_roles_map(db, current_user.id)
    if roles_by_workspace.get(workspace_id) is None:
        raise HTTPException(status_code=403, detail="Voce nao tem acesso a essa colecao")

    # Reabrir a mesma colecao em seguida nao grava outra linha: cada abertura virava uma linha
    # de auditoria (a tabela crescia sem limite e poluia a tela de auditoria). Dentro da janela
    # a visita anterior ja representa "visto recentemente".
    log_view_once(
        db,
        action="view_collection",
        entity="workspace",
        user_id=current_user.id,
        workspace_id=workspace_id,
        entity_id=workspace_id,
    )


@router.get("/reports", response_model=list[HomeReportEntry])
def list_home_reports(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Todos os relatorios que a pessoa ve pelo acesso as colecoes (ou pelo catalogo), em ordem de nome."""
    return _accessible_reports(db, current_user.id, with_catalog=True).unique()


class AboutOut(BaseModel):
    """A janela "Sobre" de um relatorio."""

    item: ItemRow
    connection_name: Optional[str] = None
    # Consultadas no Power BI na hora de abrir a janela
    last_refresh_at: Optional[str] = None
    next_refresh_at: Optional[str] = None
    last_refresh_status: Optional[str] = None
    # Quem tem acesso so vai para quem pode administrar o item
    show_access: bool


class SyncConnection(BaseModel):
    id: int
    name: str


@router.get("/about/report/{report_id}", response_model=AboutOut)
def about(report_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Dados de um relatorio para a janela "Sobre". Quem nao o ve recebe 404, igual a um que nao existe."""
    if ensure_datasets_for_reports(db):
        db.commit()
    scope = scope_of_user(db, current_user.id)
    access = scope.access
    report = db.get(Report, report_id)
    links = [row[0] for row in db.query(ReportCollection.collection_id).filter(ReportCollection.report_id == report_id)]
    allowed = report is not None and (scope.all_reports or access.has_in_report("relatorio.ver", report_id, report.collection_id, links))
    only = Scope(all_reports=False, all_datasets=False, report_ids={report_id}, access=access)
    rows = list_items(db, only, connection_id=None, workspace_id=None, kind="report", page_size=None, only_id=report_id)["items"] if allowed else []
    if not rows:
        raise HTTPException(status_code=404, detail="Item nao encontrado")
    row = ItemRow(**rows[0])
    connection = db.get(PowerBIConnection, row.connection_id) if row.connection_id is not None else None
    out = AboutOut(item=row, connection_name=connection.name if connection else None, show_access=row.can.share or scope.all_reports)

    pbi_dataset_id = report.pbi_dataset_id
    if connection and pbi_dataset_id:
        try:
            info = embed_router._get_dataset_refresh_info(connection, row.pbi_workspace_id, pbi_dataset_id)
        except (powerbi.PowerBIError, httpx.HTTPError):
            info = {}
        out.last_refresh_at = info.get("last_refresh")
        out.next_refresh_at = info.get("next_refresh")
        out.last_refresh_status = info.get("last_status")
    if not out.show_access:
        out.item.access.count = 0
        out.item.access.people = []
    return out


@router.get("/sync-connections", response_model=list[SyncConnection])
def list_sync_connections(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """As contas do Power BI que a pessoa pode sincronizar, para o botao Sincronizar do Inicio."""
    access = effective_access(db, current_user.id)
    return [
        SyncConnection(id=c.id, name=c.name)
        for c in db.query(PowerBIConnection).order_by(PowerBIConnection.name).all()
        if access.has_in_connection("conexao.sincronizar", c.id)
    ]


@router.get("/recent", response_model=list[HomeReportEntry])
def list_recent_reports(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Os relatorios que a pessoa abriu por ultimo: uma linha por relatorio, com a abertura mais recente primeiro.
    Descarta o que foi apagado ou que ela perdeu o acesso."""
    last_view = func.max(AuditLog.created_at).label("last_view")
    rows = (
        db.query(AuditLog.entity_id, last_view)
        .filter(
            AuditLog.user_id == current_user.id,
            AuditLog.action == "view_report",
            AuditLog.entity_id.isnot(None),
        )
        .group_by(AuditLog.entity_id)
        .order_by(last_view.desc(), AuditLog.entity_id.desc())
        .limit(CANDIDATES)
        .all()
    )
    visible = _accessible_reports(db, current_user.id)

    entries: list[HomeReportEntry] = []
    seen: set[int] = set()
    for row in rows:
        shown_id = visible.represent(row.entity_id)
        if shown_id is None or shown_id in seen:
            continue
        seen.add(shown_id)
        entries.append(visible.entries[shown_id])
        if len(entries) >= HOME_LIMIT:
            break
    return entries


@router.get("/recommended", response_model=list[HomeReportEntry])
def list_recommended_reports(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Os mais abertos nos ultimos 30 dias entre os relatorios que a pessoa ve. Se houver menos que o limite, completa com
    os mais novos, para a aba nunca ficar vazia numa instalacao sem historico."""
    visible = _accessible_reports(db, current_user.id)
    if not visible.entries:
        return []

    since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=RECOMMENDED_DAYS)
    opens = func.count(AuditLog.id).label("opens")
    rows = (
        db.query(AuditLog.entity_id, opens)
        .filter(AuditLog.action == "view_report", AuditLog.entity_id.isnot(None), AuditLog.created_at >= since)
        .group_by(AuditLog.entity_id)
        .limit(CANDIDATES)
        .all()
    )

    # Soma as aberturas de todos os cadastros do mesmo relatorio do Power BI
    totals: dict[int, int] = {}
    for row in rows:
        shown_id = visible.represent(row.entity_id)
        if shown_id is not None:
            totals[shown_id] = totals.get(shown_id, 0) + row.opens

    ranked = sorted(totals, key=lambda report_id: (-totals[report_id], -report_id))
    entries = [visible.entries[report_id] for report_id in ranked[:HOME_LIMIT]]
    seen = set(ranked[:HOME_LIMIT])
    if len(entries) >= HOME_LIMIT:
        return entries

    # Completa com os mais novos (maior id = cadastrado depois)
    for report_id in sorted(visible.entries, reverse=True):
        if report_id not in seen:
            entries.append(visible.entries[report_id])
        if len(entries) >= HOME_LIMIT:
            break
    return entries
