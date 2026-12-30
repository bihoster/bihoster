"""Indicadores pessoais: cada pessoa salva a visao atual de um relatorio e volta a ela.

Toda consulta filtra pela propria pessoa, inclusive para o administrador: o id de um indicador de outra pessoa responde
404, igual a um que nao existe. O acesso e decidido pelo relatorio (`relatorio.ver`)."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.access_deps import require_report_permission
from app.core.database import get_db
from app.core.report_lookup import find_report
from app.models.report_bookmark import ReportBookmark
from app.models.user import User
from app.schemas.report_bookmark import BookmarkCreate, BookmarkOut, BookmarkUpdate

MAX_PER_REPORT = 20
MAX_NAME_LENGTH = 60
MAX_STATE_BYTES = 200 * 1024

router = APIRouter(prefix="/workspaces/{workspace_id}/reports/{report_id}/bookmarks", tags=["report-bookmarks"])

can_view = require_report_permission("relatorio.ver")


def _ensure_report(db: Session, workspace_id: int, report_id: int) -> None:
    # O administrador passa na permissao mesmo com um id que nao existe nesta colecao
    if find_report(db, workspace_id, report_id) is None:
        raise HTTPException(status_code=404, detail="Relatório não encontrado")


def _own(db: Session, user_id: int, report_id: int):
    return db.query(ReportBookmark).filter(ReportBookmark.user_id == user_id, ReportBookmark.report_id == report_id)


def _own_item(db: Session, user_id: int, report_id: int, bookmark_id: int) -> ReportBookmark:
    bookmark = _own(db, user_id, report_id).filter(ReportBookmark.id == bookmark_id).first()
    if bookmark is None:
        raise HTTPException(status_code=404, detail="Indicador não encontrado")
    return bookmark


def _size(value: str, label: str) -> int:
    try:
        return len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise HTTPException(status_code=400, detail=f"{label} tem caracteres inválidos")


def _clean_name(name: str) -> str:
    name = name.strip()
    _size(name, "O nome")
    if not name:
        raise HTTPException(status_code=400, detail="Dê um nome ao indicador")
    if len(name) > MAX_NAME_LENGTH:
        raise HTTPException(status_code=400, detail=f"O nome pode ter no máximo {MAX_NAME_LENGTH} caracteres")
    return name


def _checked_state(state: str) -> str:
    if not state:
        raise HTTPException(status_code=400, detail="A visão do relatório veio vazia")
    if _size(state, "A visão do relatório") > MAX_STATE_BYTES:
        raise HTTPException(status_code=400, detail="A visão do relatório é grande demais para salvar (máximo de 200 KB)")
    return state


def _clear_default(db: Session, user_id: int, report_id: int) -> None:
    _own(db, user_id, report_id).filter(ReportBookmark.is_default.is_(True)).update(
        {"is_default": False}, synchronize_session="fetch"
    )


def _lock_user(db: Session, user_id: int) -> None:
    """Segura a linha da pessoa ate o commit, para dois pedidos ao mesmo tempo nao passarem juntos pelo limite.
    E um UPDATE que nao muda nada porque o SQLite ignora SELECT ... FOR UPDATE."""
    db.query(User).filter(User.id == user_id).update({User.id: User.id}, synchronize_session=False)


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="Outro indicador foi salvo ao mesmo tempo. Tente de novo.")


@router.get("", response_model=list[BookmarkOut])
def list_bookmarks(
    workspace_id: int, report_id: int, db: Session = Depends(get_db), current_user: User = Depends(can_view)
):
    _ensure_report(db, workspace_id, report_id)
    return _own(db, current_user.id, report_id).order_by(ReportBookmark.id).all()


@router.post("", response_model=BookmarkOut, status_code=status.HTTP_201_CREATED)
def create_bookmark(
    workspace_id: int,
    report_id: int,
    data: BookmarkCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(can_view),
):
    _ensure_report(db, workspace_id, report_id)
    name = _clean_name(data.name)
    state = _checked_state(data.state)
    _lock_user(db, current_user.id)
    if _own(db, current_user.id, report_id).count() >= MAX_PER_REPORT:
        raise HTTPException(
            status_code=409,
            detail=f"Você já tem {MAX_PER_REPORT} indicadores neste relatório. Exclua um para salvar outro.",
        )
    if data.is_default:
        _clear_default(db, current_user.id, report_id)
    bookmark = ReportBookmark(
        user_id=current_user.id, report_id=report_id, name=name, state=state, is_default=data.is_default
    )
    db.add(bookmark)
    _commit(db)
    db.refresh(bookmark)
    return bookmark


@router.put("/{bookmark_id}", response_model=BookmarkOut)
def update_bookmark(
    workspace_id: int,
    report_id: int,
    bookmark_id: int,
    data: BookmarkUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(can_view),
):
    _ensure_report(db, workspace_id, report_id)
    bookmark = _own_item(db, current_user.id, report_id, bookmark_id)
    name = None if data.name is None else _clean_name(data.name)
    state = None if data.state is None else _checked_state(data.state)
    if data.is_default:
        _clear_default(db, current_user.id, report_id)
    if name is not None:
        bookmark.name = name
    if state is not None:
        bookmark.state = state
    if data.is_default is not None:
        bookmark.is_default = data.is_default
    _commit(db)
    db.refresh(bookmark)
    return bookmark


@router.delete("/{bookmark_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_bookmark(
    workspace_id: int,
    report_id: int,
    bookmark_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(can_view),
):
    _ensure_report(db, workspace_id, report_id)
    db.delete(_own_item(db, current_user.id, report_id, bookmark_id))
    db.commit()
