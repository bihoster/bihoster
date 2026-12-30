"""Configuracao do filtro de dados (customData) de cada modelo semantico: a funcao, os campos e os valores de cada grupo e
pessoa. So de quem tem `modelo.seguranca`. Ver core/data_filter.py para as regras."""

import json
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from app.core import data_filter, dataset_security
from app.core.access_deps import require_dataset_permission
from app.core.access_engine import effective_access
from app.core.audit import log_action
from app.core.database import get_db
from app.models.catalog_sync import DatasetFilterSettings, DatasetFilterValue, PbiDataset
from app.models.user import User
from app.models.workspace import Group
from app.routers import powerbi as embed_router

router = APIRouter(prefix="/catalog/datasets/{dataset_id}/data-filter", tags=["data-filter"])

MAX_VALUE_ROWS = 5000


class FieldIn(BaseModel):
    key: str
    label: str

    @field_validator("key")
    @classmethod
    def key_valid(cls, value: str) -> str:
        return data_filter.clean_key(value)

    @field_validator("label")
    @classmethod
    def label_valid(cls, value: str) -> str:
        return data_filter.clean_label(value)


class ValueIn(BaseModel):
    group_id: Optional[int] = None
    user_id: Optional[int] = None
    field_key: str
    value: Optional[str] = None
    all_values: bool = False

    @model_validator(mode="after")
    def coherent(self):
        if (self.group_id is None) == (self.user_id is None):
            raise ValueError("Informe um grupo ou uma pessoa, so um dos dois")
        if self.all_values:
            if self.value is not None:
                raise ValueError("Com 'todos os valores' nao se informa um valor")
        else:
            self.value = data_filter.clean_value(self.value)
        return self


class DataFilterIn(BaseModel):
    role_name: str
    fields: list[FieldIn] = Field(min_length=1, max_length=data_filter.MAX_FIELDS)
    values: list[ValueIn] = Field(default_factory=list, max_length=MAX_VALUE_ROWS)

    @field_validator("role_name")
    @classmethod
    def role_valid(cls, value: str) -> str:
        return dataset_security.clean_role(value)

    @model_validator(mode="after")
    def keys_match(self):
        keys = [f.key for f in self.fields]
        if len(set(keys)) != len(keys):
            raise ValueError("Ha campos com a mesma chave")
        if any(v.field_key not in keys for v in self.values):
            raise ValueError("Ha valor de um campo que nao esta configurado")
        return self


class FieldOut(BaseModel):
    key: str
    label: str
    dax: str


class ValueOut(BaseModel):
    group_id: Optional[int] = None
    user_id: Optional[int] = None
    subject_name: str
    subject_email: Optional[str] = None
    field_key: str
    value: Optional[str] = None
    all_values: bool


class DataFilterOut(BaseModel):
    dataset_id: int
    name: str
    enabled: bool
    role_name: Optional[str] = None
    fields: list[FieldOut]
    values: list[ValueOut]
    requires_identity: Optional[bool] = None
    reports_count: int
    # O modelo ja tem funcoes mapeadas: nao da para ligar o filtro sem tira-las
    has_role_mapping: bool
    # O mesmo modelo do Power BI ja tem filtro configurado em outro cadastro dele (id): configure por la
    configured_on_dataset_id: Optional[int] = None
    # Miniaturas apagadas ao gravar (mostravam o modelo inteiro)
    thumbnails_removed: int = 0


class BlockedPersonOut(BaseModel):
    user_id: int
    name: str
    email: str
    reason: str


def _dataset_or_404(db: Session, dataset_id: int) -> PbiDataset:
    dataset = db.get(PbiDataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=404, detail="Modelo semantico nao encontrado")
    return dataset


def _own_settings(db: Session, dataset: PbiDataset) -> Optional[DatasetFilterSettings]:
    return db.query(DatasetFilterSettings).filter(DatasetFilterSettings.dataset_id == dataset.id).first()


def _out(db: Session, dataset: PbiDataset) -> DataFilterOut:
    settings = _own_settings(db, dataset)
    fields = data_filter.fields_of(settings) if settings else []
    rows = db.query(DatasetFilterValue).filter(DatasetFilterValue.dataset_id == dataset.id).order_by(DatasetFilterValue.id).all()
    groups = {g.id: g for g in db.query(Group).filter(Group.id.in_([r.group_id for r in rows if r.group_id] or [-1])).all()}
    users = {u.id: u for u in db.query(User).filter(User.id.in_([r.user_id for r in rows if r.user_id] or [-1])).all()}
    values = []
    for row in rows:
        subject = groups.get(row.group_id) if row.group_id is not None else users.get(row.user_id)
        if subject is None:
            continue
        values.append(ValueOut(
            group_id=row.group_id, user_id=row.user_id, subject_name=subject.name,
            subject_email=subject.email if row.user_id is not None else None,
            field_key=row.field_key, value=row.value, all_values=row.all_values,
        ))
    elsewhere = [s.dataset_id for s in data_filter.settings_for_model(db, dataset.pbi_dataset_id) if s.dataset_id != dataset.id]
    return DataFilterOut(
        dataset_id=dataset.id,
        name=dataset.name,
        enabled=settings is not None,
        role_name=settings.role_name if settings else None,
        fields=[FieldOut(key=f["key"], label=f["label"], dax=data_filter.suggested_dax(f["key"])) for f in fields],
        values=values,
        requires_identity=dataset.is_effective_identity_required,
        reports_count=len(data_filter.reports_of_model(db, dataset.pbi_dataset_id)),
        has_role_mapping=data_filter.has_role_grants(db, dataset.pbi_dataset_id),
        configured_on_dataset_id=elsewhere[0] if elsewhere else None,
    )


def _drop_cached_tokens(db: Session, dataset: PbiDataset) -> None:
    for report in data_filter.reports_of_model(db, dataset.pbi_dataset_id):
        embed_router.invalidate_embed_cache(report.collection_id, report.id)


@router.get("", response_model=DataFilterOut)
def get_data_filter(dataset_id: int, db: Session = Depends(get_db), _: User = Depends(require_dataset_permission("modelo.seguranca"))):
    return _out(db, _dataset_or_404(db, dataset_id))


@router.put("", response_model=DataFilterOut)
def put_data_filter(
    dataset_id: int,
    data: DataFilterIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_dataset_permission("modelo.seguranca")),
):
    """Liga o filtro ou troca a configuracao inteira (funcao, campos e valores)."""
    dataset = _dataset_or_404(db, dataset_id)
    if data_filter.has_role_grants(db, dataset.pbi_dataset_id):
        raise HTTPException(status_code=409, detail="Este modelo tem funções mapeadas. Tire o mapeamento antes de ligar o filtro de dados.")
    if any(s.dataset_id != dataset.id for s in data_filter.settings_for_model(db, dataset.pbi_dataset_id)):
        raise HTTPException(status_code=409, detail="Este modelo já tem filtro de dados em outro cadastro dele.")
    group_ids = {v.group_id for v in data.values if v.group_id is not None}
    user_ids = {v.user_id for v in data.values if v.user_id is not None}
    if group_ids and db.query(Group).filter(Group.id.in_(group_ids)).count() != len(group_ids):
        raise HTTPException(status_code=404, detail="Grupo nao encontrado")
    if user_ids and db.query(User).filter(User.id.in_(user_ids)).count() != len(user_ids):
        raise HTTPException(status_code=404, detail="Pessoa nao encontrada")

    settings = _own_settings(db, dataset)
    action = "update" if settings else "create"
    if settings is None:
        settings = DatasetFilterSettings(dataset_id=dataset.id)
        db.add(settings)
    settings.role_name = data.role_name
    settings.fields_json = json.dumps([{"key": f.key, "label": f.label} for f in data.fields], ensure_ascii=False)
    db.query(DatasetFilterValue).filter(DatasetFilterValue.dataset_id == dataset.id).delete(synchronize_session=False)
    unique = list(dict.fromkeys((v.group_id, v.user_id, v.field_key, v.value, v.all_values) for v in data.values))
    for group_id, user_id, key, value, all_values in unique:
        db.add(DatasetFilterValue(dataset_id=dataset.id, group_id=group_id, user_id=user_id, field_key=key, value=value, all_values=all_values))
    removed = data_filter.drop_thumbnails(db, data_filter.reports_of_model(db, dataset.pbi_dataset_id))
    db.commit()

    _drop_cached_tokens(db, dataset)
    log_action(  # nunca os valores
        db, action=action, entity="dataset_data_filter", user_id=current_user.id, entity_id=str(dataset.id),
        details=f"{dataset.name}: {len(data.fields)} campo(s), {len(unique)} linha(s) de valores",
    )
    out = _out(db, dataset)
    out.thumbnails_removed = removed
    return out


@router.delete("", status_code=204)
def delete_data_filter(
    dataset_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_dataset_permission("modelo.seguranca")),
):
    """Desliga o filtro e apaga os valores."""
    dataset = _dataset_or_404(db, dataset_id)
    db.query(DatasetFilterValue).filter(DatasetFilterValue.dataset_id == dataset.id).delete(synchronize_session=False)
    removed = db.query(DatasetFilterSettings).filter(DatasetFilterSettings.dataset_id == dataset.id).delete(synchronize_session=False)
    db.commit()
    _drop_cached_tokens(db, dataset)
    if removed:
        log_action(db, action="delete", entity="dataset_data_filter", user_id=current_user.id, entity_id=str(dataset.id), details=dataset.name)


@router.get("/blocked", response_model=list[BlockedPersonOut])
def blocked_people(dataset_id: int, db: Session = Depends(get_db), _: User = Depends(require_dataset_permission("modelo.seguranca"))):
    """Quem ve algum relatorio do modelo mas ficaria sem abrir por causa do filtro, e o motivo."""
    dataset = _dataset_or_404(db, dataset_id)
    settings = _own_settings(db, dataset)
    if settings is None:
        return []
    report_ids = [r.id for r in data_filter.reports_of_model(db, dataset.pbi_dataset_id)]
    blocked = []
    for user in db.query(User).order_by(User.name, User.id).all():
        access = effective_access(db, user.id)
        if not any(access.can_view_report(report_id) for report_id in report_ids):
            continue
        try:
            data_filter.custom_data_for_user(db, user.id, settings)
        except data_filter.DataFilterError as exc:
            blocked.append(BlockedPersonOut(user_id=user.id, name=user.name or user.email, email=user.email, reason=str(exc)))
    return blocked
