"""Cópia por e-mail do contrato assinado, para quem assinou e para a diretoria.

Roda depois da resposta da assinatura e nunca a impede nem a desfaz: o que dá
errado vira a situação "Falhou" no contrato e uma linha no histórico, e a equipe
pode reenviar. Cada endereço recebe a própria mensagem.
"""

import logging
from typing import Literal

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session, sessionmaker

from app.features.emprestimos import service
from app.features.emprestimos.models import Emprestimo, EmprestimoContrato
from app.features.parametros.service import emails_diretoria
from app.shared import email

logger = logging.getLogger("app")

Destino = Literal["assinante", "diretoria"]
DESTINOS: tuple[Destino, ...] = ("assinante", "diretoria")

# "Enviando" que não muda indica que o servidor parou no meio: dá para reenviar.
ENVIANDO = "Enviando"
ENVIADO = "Enviado"
FALHOU = "Falhou"

_PARA_QUEM = {"assinante": "quem assinou", "diretoria": "a diretoria"}


class EnvioIndisponivel(Exception):
    pass


def situacao_geral(db: Session) -> dict[str, bool]:
    return {
        "configurado": email.envio_configurado(),
        "tem_diretoria": bool(emails_diretoria(db)),
    }


def _enderecos(db: Session, contrato: EmprestimoContrato, destino: Destino) -> list[str]:
    if destino == "diretoria":
        return emails_diretoria(db)
    emprestimo = db.get(Emprestimo, contrato.id_emprestimo)
    return [emprestimo.email_assinante] if emprestimo and emprestimo.email_assinante else []


def _marcar(contrato: EmprestimoContrato, destino: Destino, situacao: str) -> None:
    setattr(contrato, f"envio_{destino}", situacao)


def _mensagem(db: Session, contrato: EmprestimoContrato, destino: Destino) -> tuple[str, str, str]:
    renovacao = contrato.tipo == "Renovação"
    documento = "termo de renovação" if renovacao else "contrato"
    emprestimo = db.get(Emprestimo, contrato.id_emprestimo)
    numero = emprestimo.numero_contrato or f"#{emprestimo.id}"

    if destino == "assinante":
        nome = service.quem_assina(db, emprestimo).nome
        inicio = f"Olá, {nome}!\n\nSegue em anexo a sua cópia do {documento} assinado"
    else:
        inicio = f"Segue em anexo a cópia do {documento} assinado"
    texto = (
        f"{inicio} do Empréstimo Solidário ({numero}).\n\n"
        "Casa de Apoio Amor Fraterno\n"
        "Abrigo: (42) 3522-7765\n"
    )
    arquivo = "termo-renovacao" if renovacao else "contrato-emprestimo"
    return (
        f"Cópia do {documento} do Empréstimo Solidário",
        texto,
        f"{arquivo}-{emprestimo.id}.pdf",
    )


def _enviar(db: Session, contrato: EmprestimoContrato, destino: Destino, id_usuario: int) -> None:
    enderecos = _enderecos(db, contrato, destino)
    assunto, texto, arquivo = _mensagem(db, contrato, destino)
    pdf = contrato.pdf
    # Encerra a transação: o servidor de e-mail pode demorar.
    db.commit()

    enviados = 0
    motivo = "não há endereço cadastrado"
    for endereco in enderecos:
        try:
            email.enviar(endereco, assunto, texto, arquivo, pdf)
            enviados += 1
        except email.EnvioFalhou as exc:
            motivo = str(exc)
            logger.warning("Contrato %s não enviado para %s: %s", contrato.id, destino, motivo)

    completo = bool(enderecos) and enviados == len(enderecos)
    _marcar(contrato, destino, ENVIADO if completo else FALHOU)
    db.commit()

    documento = "Termo de renovação" if contrato.tipo == "Renovação" else "Contrato"
    if completo:
        observacao = f"{documento} enviado por e-mail para {_PARA_QUEM[destino]}."
    else:
        parcial = f" Enviado para {enviados} de {len(enderecos)} endereços." if enviados else ""
        observacao = (
            f"{documento} não enviado por e-mail para {_PARA_QUEM[destino]}: {motivo}.{parcial}"
        )
    service._registrar_historico(
        db,
        contrato.id_emprestimo,
        id_usuario,
        "E-mail enviado" if completo else "E-mail não enviado",
        observacao,
    )


def _enviar_em_segundo_plano(
    fabrica: sessionmaker, contrato_id: int, destinos: list[Destino], id_usuario: int
) -> None:
    for destino in destinos:
        with fabrica() as db:
            try:
                _enviar(db, db.get(EmprestimoContrato, contrato_id), destino, id_usuario)
            except Exception as exc:  # noqa: BLE001 - a assinatura já valeu; só registra
                # Sem o texto do erro, que pode trazer dados do contrato.
                logger.error("Envio do contrato %s falhou: %s", contrato_id, type(exc).__name__)
                db.rollback()
                _marcar(db.get(EmprestimoContrato, contrato_id), destino, FALHOU)
                db.commit()


def agendar(tarefas: BackgroundTasks, db: Session, contrato: EmprestimoContrato) -> None:
    """Chamado logo depois da assinatura, que já está gravada."""
    if not email.envio_configurado():
        return
    contrato_id, id_usuario = contrato.id, contrato.id_usuario
    try:
        destinos = [d for d in DESTINOS if _enderecos(db, contrato, d)]
        for destino in destinos:
            _marcar(contrato, destino, ENVIANDO)
        db.commit()
    except Exception as exc:  # noqa: BLE001 - e-mail nunca derruba a assinatura
        logger.error("Envio do contrato %s não agendado: %s", contrato_id, type(exc).__name__)
        db.rollback()
        return
    if destinos:
        fabrica = sessionmaker(bind=db.get_bind(), autoflush=False)
        tarefas.add_task(_enviar_em_segundo_plano, fabrica, contrato_id, destinos, id_usuario)


def reenviar(
    db: Session, contrato: EmprestimoContrato, destino: Destino, id_usuario: int
) -> EmprestimoContrato:
    if not email.envio_configurado():
        raise EnvioIndisponivel("O envio de e-mails está desligado neste sistema.")
    if not _enderecos(db, contrato, destino):
        raise EnvioIndisponivel(
            "Informe o e-mail de quem assina nos dados do empréstimo."
            if destino == "assinante"
            else "Nenhum e-mail da diretoria foi cadastrado nos parâmetros."
        )
    _enviar(db, contrato, destino, id_usuario)
    db.refresh(contrato)
    return contrato
