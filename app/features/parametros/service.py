from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.features.parametros.models import Parametro
from app.shared.email import envio_configurado

EMAILS_DIRETORIA = "emails_diretoria"


def emails_diretoria(db: Session) -> list[str]:
    parametro = db.get(Parametro, EMAILS_DIRETORIA)
    return list(parametro.valor) if parametro else []


def buscar(db: Session) -> dict:
    parametro = db.get(Parametro, EMAILS_DIRETORIA)
    return {
        "emails_diretoria": list(parametro.valor) if parametro else [],
        "envio_configurado": envio_configurado(),
        "atualizado_em": parametro.atualizado_em if parametro else None,
        "atualizado_por": parametro.usuario.nome_exibido if parametro else None,
    }


def salvar(db: Session, emails: list[str], id_usuario: int) -> dict:
    db.merge(
        Parametro(
            chave=EMAILS_DIRETORIA,
            valor=emails,
            id_usuario=id_usuario,
            atualizado_em=datetime.now(UTC),
        )
    )
    db.commit()
    return buscar(db)
