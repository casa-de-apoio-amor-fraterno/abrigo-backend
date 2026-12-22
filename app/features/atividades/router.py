from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.features.atividades import service
from app.features.atividades.schemas import AtividadeResponse, Tipo
from app.features.auth.dependencies import UsuarioLogado, usuario_atual

router = APIRouter()


@router.get("", response_model=list[AtividadeResponse])
def listar(
    limite: int = Query(default=20, ge=1, le=50),
    tipo: list[Tipo] | None = Query(default=None),
    usuario: UsuarioLogado = Depends(usuario_atual),
    db: Session = Depends(get_db),
) -> list[AtividadeResponse]:
    """Últimas ações do setor, para a tela inicial do CAAF. O administrador do CAAF
    vê as de todos; os demais, só as próprias."""
    return service.listar(db, limite, None if usuario.administrador else usuario.id, tipo)
