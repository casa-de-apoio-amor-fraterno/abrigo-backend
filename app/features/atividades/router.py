from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.atividades import service
from app.features.atividades.schemas import AtividadeResponse
from app.features.auth.dependencies import usuario_atual

router = APIRouter(dependencies=[Depends(usuario_atual)])


@router.get("", response_model=list[AtividadeResponse])
def listar(
    limite: int = Query(default=20, ge=1, le=50), db: Session = Depends(get_db)
) -> list[AtividadeResponse]:
    """Últimas ações do setor, para a tela inicial do CAAF."""
    return service.listar(db, limite)
