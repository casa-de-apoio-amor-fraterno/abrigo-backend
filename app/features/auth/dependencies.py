from dataclasses import dataclass, field

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.token import SETOR, CaafIndisponivel, TokenInvalido, ler_token
from app.features.usuarios import service as usuarios_service

# Perfis do setor `abrigo`, definidos no CAAF (features/setores/perfis.py).
GERAL = "geral"
ASSISTENTE_SOCIAL = "assistente_social"

_esquema_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class UsuarioLogado:
    # Id da tabela `usuario` do Abrigo, não o do CAAF: é ele que os
    # registros guardam em `id_usuario`.
    id: int
    nome: str
    # Vem sempre do token; a coluna `usuario.perfil` é só histórico.
    perfil: str
    # Administrador do CAAF. O Abrigo não tem perfil de gerente; não muda o que
    # a pessoa pode fazer aqui, só o que ela vê nas atividades recentes.
    administrador: bool = False
    # Para chamar o CAAF em nome desta pessoa. Fora do `repr`: não pode ir para o log.
    token: str = field(default="", repr=False)


def usuario_atual(
    credenciais: HTTPAuthorizationCredentials | None = Depends(_esquema_bearer),
    db: Session = Depends(get_db),
) -> UsuarioLogado:
    if credenciais is None:
        raise HTTPException(status_code=401, detail="Entre pelo CAAF para continuar")
    try:
        dados = ler_token(credenciais.credentials)
        caaf_id = int(dados["sub"])
    except CaafIndisponivel as exc:
        raise HTTPException(status_code=503, detail="O CAAF está fora do ar") from exc
    except (TokenInvalido, ValueError) as exc:
        raise HTTPException(status_code=401, detail="Sessão inválida ou expirada") from exc

    perfil = dados.get("setores", {}).get(SETOR)
    if perfil not in (GERAL, ASSISTENTE_SOCIAL):
        raise HTTPException(status_code=403, detail="Sem acesso ao Abrigo")

    usuario = usuarios_service.obter_ou_criar(db, caaf_id, dados.get("nome", ""))
    return UsuarioLogado(
        id=usuario.id,
        nome=usuario.nome,
        perfil=perfil,
        administrador=dados["setores"].get("caaf") == "administrador",
        token=credenciais.credentials,
    )


def exigir_perfil(*perfis: str):
    """Dependência que restringe um endpoint a um ou mais perfis do Abrigo.

    Regra nova — o legado (Delphi) não implementava nenhum controle de
    acesso por perfil; qualquer usuário logado via `untFrmLogin` conseguia
    abrir qualquer tela, incluindo avaliação social e composição familiar
    (dados sensíveis). Ver `app/features/pessoas/pessoa.legacy.md`.
    """

    def verificador(usuario: UsuarioLogado = Depends(usuario_atual)) -> UsuarioLogado:
        if usuario.perfil not in perfis:
            raise HTTPException(status_code=403, detail="Acesso restrito a este perfil")
        return usuario

    return verificador
