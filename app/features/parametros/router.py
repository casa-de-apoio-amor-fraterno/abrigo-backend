from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.auth.dependencies import GERAL, UsuarioLogado, exigir_perfil
from app.features.parametros import service
from app.features.parametros.schemas import ParametrosResponse, ParametrosUpdate

somente_geral = exigir_perfil(GERAL)
router = APIRouter(dependencies=[Depends(somente_geral)])


@router.get("", response_model=ParametrosResponse)
def buscar(db: Session = Depends(get_db)) -> dict:
    return service.buscar(db)


@router.put("", response_model=ParametrosResponse)
def salvar(
    dados: ParametrosUpdate,
    usuario: UsuarioLogado = Depends(somente_geral),
    db: Session = Depends(get_db),
) -> dict:
    return service.salvar(db, dados.emails_diretoria, usuario.id)
