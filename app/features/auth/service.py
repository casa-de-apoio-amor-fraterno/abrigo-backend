from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import criar_token_acesso, hash_senha, verificar_senha
from app.core.senha import SenhaFraca, validar_senha_forte
from app.features.usuarios.models import Usuario


class CredenciaisInvalidas(Exception):
    pass


def autenticar(db: Session, login: str, senha: str) -> Usuario:
    usuario = db.scalar(select(Usuario).where(func.lower(Usuario.login) == login.lower()))
    if usuario is None:
        raise CredenciaisInvalidas

    # Correção deliberada em relação ao legado: untFrmLogin.pas nunca checava
    # `ativo` — um usuário desativado ainda conseguia logar. Ver usuario.legacy.md.
    if not usuario.ativo:
        raise CredenciaisInvalidas

    if usuario.senha_hash:
        if not verificar_senha(senha, usuario.senha_hash):
            raise CredenciaisInvalidas
    else:
        # Compatibilidade com o sistema legado: senha em texto plano.
        # Ver app/features/usuarios/usuario.legacy.md.
        if usuario.senha != senha:
            raise CredenciaisInvalidas

        usuario.senha_hash = hash_senha(senha)
        usuario.senha = None
        db.commit()
        db.refresh(usuario)

    return usuario


def gerar_sessao(usuario: Usuario) -> tuple[str, str, str, int, bool]:
    token = criar_token_acesso(usuario.id)
    return usuario.nome, token, usuario.perfil, usuario.id, usuario.trocar_senha


def alterar_senha(db: Session, usuario: Usuario, senha_atual: str, nova_senha: str) -> None:
    """Troca a senha do próprio usuário (exige a senha atual) e encerra a
    obrigação de troca. Levanta `CredenciaisInvalidas` se a atual estiver errada
    e `SenhaFraca` se a nova não atender às regras."""
    if usuario.senha_hash:
        atual_confere = verificar_senha(senha_atual, usuario.senha_hash)
    else:
        atual_confere = usuario.senha is not None and usuario.senha == senha_atual
    if not atual_confere:
        raise CredenciaisInvalidas

    validar_senha_forte(nova_senha, usuario.login)
    if nova_senha == senha_atual:
        raise SenhaFraca("A nova senha precisa ser diferente da atual.")

    usuario.senha_hash = hash_senha(nova_senha)
    usuario.senha = None
    usuario.trocar_senha = False
    db.commit()
