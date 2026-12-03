from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import decodificar_token
from app.features.usuarios.models import Usuario

_esquema_bearer = HTTPBearer(auto_error=False)

MENSAGEM_TROCA_OBRIGATORIA = "Troca de senha obrigatória"


def usuario_autenticado(
    credenciais: HTTPAuthorizationCredentials | None = Depends(_esquema_bearer),
    db: Session = Depends(get_db),
) -> Usuario:
    if credenciais is None:
        raise HTTPException(status_code=401, detail="Não autenticado")

    usuario_id = decodificar_token(credenciais.credentials)
    if usuario_id is None:
        raise HTTPException(status_code=401, detail="Token inválido ou expirado")

    usuario = db.get(Usuario, usuario_id)
    if usuario is None or not usuario.ativo:
        raise HTTPException(status_code=401, detail="Usuário inválido")

    return usuario


def usuario_atual(usuario: Usuario = Depends(usuario_autenticado)) -> Usuario:
    """Usuário logado e liberado para usar o sistema: quem ainda precisa trocar
    a senha (migrado do legado ou redefinida por um administrador) só alcança
    `usuario_autenticado` — os endpoints de troca de senha e de sessão."""
    if usuario.trocar_senha:
        raise HTTPException(status_code=403, detail=MENSAGEM_TROCA_OBRIGATORIA)
    return usuario


def exigir_perfil(*perfis: str):
    """Dependência que restringe um endpoint a um ou mais `Usuario.perfil`.

    Regra nova — o legado (Delphi) não implementava nenhum controle de
    acesso por perfil; qualquer usuário logado via `untFrmLogin` conseguia
    abrir qualquer tela, incluindo avaliação social e composição familiar
    (dados sensíveis). Ver `app/features/pessoas/pessoa.legacy.md`.
    """

    def verificador(usuario: Usuario = Depends(usuario_atual)) -> Usuario:
        if usuario.perfil not in perfis:
            raise HTTPException(status_code=403, detail="Acesso restrito a este perfil")
        return usuario

    return verificador
