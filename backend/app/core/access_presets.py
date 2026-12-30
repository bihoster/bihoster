"""Presets em linguagem simples para dar acesso a um relatorio ou a um modelo: Ver; Ver e exportar (ou atualizar); Gerenciar.
Eles so preenchem as caixas: o que fica guardado e a lista de itens, e "Personalizar" mexe item por item."""

# O que um nivel precisa ter para alcancar o modelo do relatorio (os itens de assinatura e alerta nao contam)
_MANAGE_CORE = ("relatorio.ver", "relatorio.compartilhar", "relatorio.exportar", "relatorio.editar", "relatorio.miniatura", "powerbi.atualizar")
# As proprias assinaturas e alertas
_OWN_SENDS = ("assinatura.ver", "assinatura.criar", "assinatura.editar", "assinatura.excluir", "assinatura.executar",
              "alerta.ver", "alerta.criar", "alerta.editar", "alerta.excluir")
# As de outras pessoas
_OTHERS_SENDS = ("assinatura.ver-outras", "assinatura.editar-outras", "assinatura.excluir-outras", "assinatura.executar-outras",
                 "alerta.ver-outras", "alerta.editar-outras", "alerta.excluir-outras")

PRESETS: dict[str, dict[str, tuple[str, ...]]] = {
    "report": {
        "ver": ("relatorio.ver",),
        "exportar": ("relatorio.ver", "relatorio.exportar"),
        "gerenciar": (*_MANAGE_CORE, *_OWN_SENDS),
        "administrar": (*_MANAGE_CORE, *_OWN_SENDS, *_OTHERS_SENDS, "relatorio.excluir", "relatorio.dados"),
    },
    "dataset": {
        "ver": ("modelo.ver",),
        "atualizar": ("modelo.ver", "modelo.atualizar", "modelo.historico"),
        "gerenciar": ("modelo.ver", "modelo.atualizar", "modelo.historico", "modelo.seguranca", "modelo.compartilhar"),
    },
    "connection": {
        "sincronizar": ("conexao.sincronizar",),
    },
    "service": {
        "acessar": ("servico.acessar",),
    },
}

LABELS: dict[str, dict[str, str]] = {
    "report": {"ver": "Ver", "exportar": "Ver e exportar", "gerenciar": "Gerenciar", "administrar": "Administrador"},
    "dataset": {"ver": "Ver", "atualizar": "Ver e atualizar", "gerenciar": "Gerenciar"},
    "connection": {"sincronizar": "Sincronizar"},
    "service": {"acessar": "Acessar"},
}


def model_keys_of_report(report_keys: set[str]) -> tuple[str, ...]:
    """O que o acesso dado direto num relatorio vale no modelo semantico dele: o nivel Gerenciar atualiza e ve o
    historico; o Administrador tambem configura a seguranca e da acesso ao modelo. Os demais niveis, nada."""
    if "relatorio.dados" in report_keys:
        return PRESETS["dataset"]["gerenciar"]
    if set(_MANAGE_CORE) <= report_keys:
        return PRESETS["dataset"]["atualizar"]
    return ()


def preset_of(kind: str, keys: set[str]) -> str | None:
    """O nome do preset que resume exatamente estas permissoes, "personalizado" se nenhum, None se nao ha nenhuma."""
    if not keys:
        return None
    for name, preset_keys in PRESETS[kind].items():
        if set(preset_keys) == keys:
            return name
    return "personalizado"
