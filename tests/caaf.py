"""Tokens de teste, como se o CAAF tivesse emitido."""

from datetime import UTC, datetime, timedelta

import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

CHAVE = Ed25519PrivateKey.generate()


def cabecalho_token(chave=CHAVE, **mudancas) -> dict[str, str]:
    dados = {
        "iss": "caaf",
        "sub": "7",
        "nome": "Bia",
        "setores": {"abrigo": "geral"},
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        **mudancas,
    }
    return {"Authorization": f"Bearer {jwt.encode(dados, chave, algorithm='EdDSA')}"}


def cabecalho(usuario) -> dict[str, str]:
    """Cabeçalho de quem já tem linha local. Nos testes, a coluna `perfil` só
    serve para dizer qual perfil vai no token."""
    return cabecalho_token(
        sub=str(usuario.caaf_id), nome=usuario.nome, setores={"abrigo": usuario.perfil}
    )
