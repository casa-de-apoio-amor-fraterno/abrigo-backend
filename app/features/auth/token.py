"""Leitura do token emitido pelo CAAF. O Abrigo não emite tokens nem confere senhas."""

import jwt

from app.core.config import settings

SETOR = "abrigo"
EMISSOR = "caaf"

# Guarda as chaves públicas em memória para não consultar o CAAF a cada chamada.
_chaves = jwt.PyJWKClient(settings.caaf_jwks_url, cache_keys=True, lifespan=3600, timeout=5)


class TokenInvalido(Exception):
    pass


class CaafIndisponivel(Exception):
    pass


def ler_token(token: str) -> dict:
    try:
        chave = _chaves.get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            chave.key,
            algorithms=["EdDSA"],
            issuer=EMISSOR,
            options={"require": ["exp", "sub", "iss"]},
        )
    except jwt.PyJWKClientConnectionError as exc:
        raise CaafIndisponivel from exc
    except jwt.PyJWTError as exc:
        raise TokenInvalido from exc
