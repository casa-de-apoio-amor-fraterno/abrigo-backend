from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from app.features.auth.dependencies import UsuarioLogado, usuario_atual

router = APIRouter()


class UsuarioResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    nome: str
    perfil: str


@router.get("/eu", response_model=UsuarioResponse)
def eu(usuario: UsuarioLogado = Depends(usuario_atual)) -> UsuarioLogado:
    """Quem está logado. O `id` é o do Abrigo, usado nos registros (`id_usuario`)."""
    return usuario
