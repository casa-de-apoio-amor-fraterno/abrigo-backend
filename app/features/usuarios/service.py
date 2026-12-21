from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.features.usuarios.models import Usuario


def _por_caaf_id(db: Session, caaf_id: int) -> Usuario | None:
    return db.scalar(select(Usuario).where(Usuario.caaf_id == caaf_id))


def obter_ou_criar(db: Session, caaf_id: int, nome: str) -> Usuario:
    """Linha local de quem entrou pelo CAAF, criada no primeiro acesso.

    Procura só pelo id do CAAF: usuário antigo com o mesmo nome é outra linha.
    """
    usuario = _por_caaf_id(db, caaf_id)
    if usuario is None:
        usuario = Usuario(caaf_id=caaf_id, nome=nome)
        db.add(usuario)
        try:
            db.commit()
        except IntegrityError:
            # A tela faz várias chamadas ao mesmo tempo: outra pode ter criado antes.
            db.rollback()
            usuario = _por_caaf_id(db, caaf_id)
            if usuario is None:
                raise
    elif nome and usuario.nome != nome:
        usuario.nome = nome
        db.commit()
    return usuario
