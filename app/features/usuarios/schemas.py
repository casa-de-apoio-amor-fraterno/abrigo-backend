from pydantic import BaseModel, ConfigDict, Field

PERFIS = ("Administrador", "Assistente Social", "Geral")


class UsuarioResponse(BaseModel):
    """Nunca expõe `senha`/`senha_hash`."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    login: str
    nome: str
    perfil: str
    ativo: bool
    trocar_senha: bool


class UsuarioCreate(BaseModel):
    login: str = Field(min_length=3, max_length=60)
    nome: str = Field(min_length=1, max_length=60)
    perfil: str
    senha: str


class UsuarioUpdate(BaseModel):
    nome: str = Field(min_length=1, max_length=60)
    perfil: str
    ativo: bool


class RedefinirSenhaRequest(BaseModel):
    nova_senha: str
