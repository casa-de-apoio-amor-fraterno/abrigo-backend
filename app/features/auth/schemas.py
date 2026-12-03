from pydantic import BaseModel


class LoginRequest(BaseModel):
    usuario: str
    senha: str


class SessaoResponse(BaseModel):
    nome: str
    token: str
    perfil: str
    usuario_id: int
    # True => o frontend leva direto para a tela de troca de senha; a API
    # recusa (403) qualquer outro endpoint até a senha ser trocada.
    trocar_senha: bool = False


class AlterarSenhaRequest(BaseModel):
    senha_atual: str
    nova_senha: str
