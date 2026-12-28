"""Mostra a chave de identidade de um servico do portao: `python -m app.identity_key taskhoster`.

Quem tem a chave confere o cabecalho X-BH-Identity que o portao manda a aquele servico."""

import sys

from app.core import gateway


def main(argv: list[str]) -> int:
    slug = argv[0].strip().lower() if len(argv) == 1 else ""
    if not gateway.SLUG_RE.fullmatch(slug):
        print("Uso: python -m app.identity_key <identificador-do-servico>", file=sys.stderr)
        return 2
    if not gateway.enabled():
        print("O portao de servicos nao esta configurado (GATEWAY_SHARED_SECRET e GATEWAY_BASE_DOMAIN).", file=sys.stderr)
        return 1
    print(gateway.identity_key(slug))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
