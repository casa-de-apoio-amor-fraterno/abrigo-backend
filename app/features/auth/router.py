from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.database import get_db
from app.core.senha import SenhaFraca
from app.features.auth import service
from app.features.auth.dependencies import usuario_autenticado
from app.features.auth.schemas import AlterarSenhaRequest, LoginRequest, SessaoResponse
from app.features.usuarios.models import Usuario

router = APIRouter()


@router.post("/login", response_model=SessaoResponse)
def login(dados: LoginRequest, request: Request, db: Session = Depends(get_db)) -> SessaoResponse:
    chave = (request.client.host if request.client else "desconhecido", dados.usuario)

    if rate_limit.limite_excedido(chave):
        raise HTTPException(
            status_code=429, detail="Muitas tentativas de login. Tente novamente mais tarde."
        )

    try:
        usuario = service.autenticar(db, dados.usuario, dados.senha)
    except service.CredenciaisInvalidas as exc:
        rate_limit.registrar_falha(chave)
        raise HTTPException(status_code=401, detail="Usuário ou senha inválidos") from exc

    rate_limit.limpar(chave)
    nome, token, perfil, usuario_id, trocar_senha = service.gerar_sessao(usuario)
    return SessaoResponse(
        nome=nome, token=token, perfil=perfil, usuario_id=usuario_id, trocar_senha=trocar_senha
    )


@router.post("/alterar-senha", status_code=204)
def alterar_senha(
    dados: AlterarSenhaRequest,
    request: Request,
    usuario: Usuario = Depends(usuario_autenticado),
    db: Session = Depends(get_db),
) -> None:
    # Mesmo limitador do login: com um token roubado dá pra tentar adivinhar
    # a senha atual por aqui.
    chave = (request.client.host if request.client else "desconhecido", f"alterar:{usuario.login}")
    if rate_limit.limite_excedido(chave):
        raise HTTPException(status_code=429, detail="Muitas tentativas. Tente novamente mais tarde.")

    try:
        service.alterar_senha(db, usuario, dados.senha_atual, dados.nova_senha)
    except service.CredenciaisInvalidas as exc:
        rate_limit.registrar_falha(chave)
        raise HTTPException(status_code=400, detail="Senha atual incorreta.") from exc
    except SenhaFraca as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    rate_limit.limpar(chave)
