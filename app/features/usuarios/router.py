from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.senha import SenhaFraca
from app.features.auth.dependencies import exigir_perfil
from app.features.usuarios import service
from app.features.usuarios.models import Usuario
from app.features.usuarios.schemas import (
    RedefinirSenhaRequest,
    UsuarioCreate,
    UsuarioResponse,
    UsuarioUpdate,
)

_admin = exigir_perfil("Administrador")

router = APIRouter(dependencies=[Depends(_admin)])


def _buscar_ou_404(db: Session, usuario_id: int) -> Usuario:
    usuario = service.buscar(db, usuario_id)
    if usuario is None:
        raise HTTPException(status_code=404, detail="Usuário não encontrado")
    return usuario


@router.get("", response_model=list[UsuarioResponse])
def listar(db: Session = Depends(get_db)) -> list[UsuarioResponse]:
    return [UsuarioResponse.model_validate(u) for u in service.listar(db)]


@router.get("/{usuario_id}", response_model=UsuarioResponse)
def buscar(usuario_id: int, db: Session = Depends(get_db)) -> UsuarioResponse:
    return UsuarioResponse.model_validate(_buscar_ou_404(db, usuario_id))


@router.post("", response_model=UsuarioResponse, status_code=201)
def criar(dados: UsuarioCreate, db: Session = Depends(get_db)) -> UsuarioResponse:
    try:
        return UsuarioResponse.model_validate(service.criar(db, dados))
    except service.LoginJaExiste as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (service.PerfilInvalido, SenhaFraca) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/{usuario_id}", response_model=UsuarioResponse)
def atualizar(
    usuario_id: int,
    dados: UsuarioUpdate,
    executor: Usuario = Depends(_admin),
    db: Session = Depends(get_db),
) -> UsuarioResponse:
    usuario = _buscar_ou_404(db, usuario_id)
    try:
        return UsuarioResponse.model_validate(service.atualizar(db, usuario, dados, executor))
    except (service.PerfilInvalido, service.AutoProtecao) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/{usuario_id}/redefinir-senha", status_code=204)
def redefinir_senha(
    usuario_id: int, dados: RedefinirSenhaRequest, db: Session = Depends(get_db)
) -> None:
    """Define uma senha provisória: o usuário será obrigado a trocá-la no próximo login."""
    usuario = _buscar_ou_404(db, usuario_id)
    try:
        service.redefinir_senha(db, usuario, dados.nova_senha)
    except SenhaFraca as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
