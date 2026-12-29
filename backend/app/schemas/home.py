from typing import Optional

from pydantic import BaseModel


class HomeReportEntry(BaseModel):
    """Um relatorio da tela inicial. A colecao devolvida e uma coleção que a pessoa acessa (a do relatorio ou, se ela so ve
    outra coleção em que ele tambem aparece, essa), e por ela que o relatorio se abre."""

    id: int
    name: str
    collection_id: int
    collection_name: str
    collection_icon: Optional[str] = None
    collection_color: Optional[str] = None
    thumbnail_url: Optional[str] = None
    display_type: str
    # Importado que ainda nao recebeu acesso nenhum (so o administrador o ve)
    pending: bool = False
    # Falso para quem so o ve pelo catalogo de relatorios
    can_open: bool = True
    # Continua so na Raiz (importado e sem coleção)
    in_root: bool = False
    # Sumiu do tenant na ultima sincronizacao
    missing: bool = False
    # O modelo do relatorio e o que a pessoa pode fazer, para o menu de tres pontinhos
    dataset_id: Optional[int] = None
    dataset_name: Optional[str] = None
    can_share: bool = False
    can_folders: bool = False
    can_security: bool = False
    can_refresh: bool = False
    can_history: bool = False
