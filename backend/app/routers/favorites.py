from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.access_engine import effective_access
from app.core.workspace_deps import is_platform_admin
from app.models.favorite import Favorite
from app.models.report import Report
from app.models.user import User
from app.routers.auth import get_current_user
from app.schemas.report import ReportOut

router = APIRouter(prefix="/favorites", tags=["favorites"])


@router.get("/", response_model=list[ReportOut])
def list_favorites(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """So retorna favoritos cujas colecoes o usuario ainda tem acesso -- evita vazar
    nome/metadado de um relatorio depois que o acesso a colecao foi revogado."""
    reports = (
        db.query(Report)
        .join(Favorite, Favorite.report_id == Report.id)
        .filter(Favorite.user_id == current_user.id)
        .all()
    )
    # O administrador ve todos, inclusive os importados que ficam na Raiz (fora do mapa de coleções)
    if is_platform_admin(db, current_user.id):
        return reports
    access = effective_access(db, current_user.id)
    return [r for r in reports if access.can_view_report(r.id)]


@router.post("/{report_id}", status_code=status.HTTP_201_CREATED)
def add_favorite(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    report = db.query(Report).get(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Relatorio nao encontrado")
    if not effective_access(db, current_user.id).can_view_report(report.id):
        raise HTTPException(status_code=404, detail="Relatorio nao encontrado")

    exists = (
        db.query(Favorite)
        .filter(Favorite.user_id == current_user.id, Favorite.report_id == report_id)
        .first()
    )
    if exists:
        return {"detail": "Ja esta nos favoritos"}

    db.add(Favorite(user_id=current_user.id, report_id=report_id))
    db.commit()
    return {"detail": "Adicionado aos favoritos"}


@router.delete("/{report_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_favorite(
    report_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    favorite = (
        db.query(Favorite)
        .filter(Favorite.user_id == current_user.id, Favorite.report_id == report_id)
        .first()
    )
    if favorite:
        db.delete(favorite)
        db.commit()
