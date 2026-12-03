from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.security import hash_senha
from app.core.senha import validar_senha_forte
from app.features.usuarios.models import Usuario
from app.features.usuarios.schemas import PERFIS, UsuarioCreate, UsuarioUpdate


class PerfilInvalido(ValueError):
    pass


class LoginJaExiste(ValueError):
    pass


class AutoProtecao(ValueError):
    """O administrador não pode se desativar nem rebaixar — evita ficar sem acesso."""


def listar(db: Session) -> list[Usuario]:
    return list(db.scalars(select(Usuario).order_by(func.lower(Usuario.nome))).all())


def buscar(db: Session, usuario_id: int) -> Usuario | None:
    return db.get(Usuario, usuario_id)


def _validar_perfil(perfil: str) -> None:
    if perfil not in PERFIS:
        raise PerfilInvalido(f"Perfil inválido. Use um destes: {', '.join(PERFIS)}.")


def criar(db: Session, dados: UsuarioCreate) -> Usuario:
    login = dados.login.strip()
    _validar_perfil(dados.perfil)
    validar_senha_forte(dados.senha, login)
    if db.scalar(select(Usuario).where(func.lower(Usuario.login) == login.lower())) is not None:
        raise LoginJaExiste("Já existe um usuário com esse login.")

    usuario = Usuario(
        login=login,
        nome=dados.nome.strip(),
        perfil=dados.perfil,
        ativo=True,
        senha_hash=hash_senha(dados.senha),
        trocar_senha=True,  # a senha inicial é conhecida por quem cadastrou
    )
    db.add(usuario)
    db.commit()
    db.refresh(usuario)
    return usuario


def atualizar(db: Session, usuario: Usuario, dados: UsuarioUpdate, executor: Usuario) -> Usuario:
    _validar_perfil(dados.perfil)
    if usuario.id == executor.id and (not dados.ativo or dados.perfil != "Administrador"):
        raise AutoProtecao("Você não pode desativar nem rebaixar o seu próprio usuário.")

    usuario.nome = dados.nome.strip()
    usuario.perfil = dados.perfil
    usuario.ativo = dados.ativo
    db.commit()
    db.refresh(usuario)
    return usuario


def redefinir_senha(db: Session, usuario: Usuario, nova_senha: str) -> None:
    validar_senha_forte(nova_senha, usuario.login)
    usuario.senha_hash = hash_senha(nova_senha)
    usuario.senha = None
    usuario.trocar_senha = True
    db.commit()
