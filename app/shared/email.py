"""Envio de e-mail por SMTP, configurado só por variáveis de ambiente.

Nada daqui escreve endereço, senha ou resposta do servidor em log: quem chama
recebe um `EnvioFalhou` com um motivo que pode ser mostrado à equipe.
"""

import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Annotated

from pydantic import AfterValidator
from pydantic_core import PydanticCustomError

from app.core.config import settings
from app.shared.modelo_email import CABECALHO_PNG, Conteudo

TEMPO_LIMITE_SEGUNDOS = 20
TAMANHO_MAXIMO = 254
NOME_REMETENTE = "Casa de Apoio Amor Fraterno"
_FORMATO = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")


def _validar(valor: str) -> str:
    valor = valor.strip()
    if len(valor) > TAMANHO_MAXIMO or not _FORMATO.fullmatch(valor):
        raise PydanticCustomError("email", "Informe um e-mail válido, como nome@exemplo.org.")
    return valor


def _validar_opcional(valor: str | None) -> str | None:
    return _validar(valor) if valor and valor.strip() else None


Email = Annotated[str, AfterValidator(_validar)]
EmailOpcional = Annotated[str | None, AfterValidator(_validar_opcional)]


class EnvioFalhou(Exception):
    """O motivo não traz endereço nem detalhe do servidor."""


def envio_configurado() -> bool:
    return settings.email_configurado


def _conectar() -> smtplib.SMTP:
    porta = settings.smtp_porta
    if settings.smtp_seguranca == "ssl":
        return smtplib.SMTP_SSL(
            settings.smtp_servidor,
            porta,
            timeout=TEMPO_LIMITE_SEGUNDOS,
            context=ssl.create_default_context(),
        )
    return smtplib.SMTP(settings.smtp_servidor, porta, timeout=TEMPO_LIMITE_SEGUNDOS)


def enviar(destinatario: str, conteudo: Conteudo, nome_anexo: str, pdf: bytes) -> None:
    """Uma mensagem para um único endereço, com um PDF anexado."""
    if not envio_configurado():
        raise EnvioFalhou("o envio de e-mails está desligado")

    mensagem = EmailMessage()
    mensagem["Subject"] = conteudo.assunto
    mensagem["From"] = formataddr((NOME_REMETENTE, settings.email_remetente))
    mensagem["To"] = destinatario
    # Sem o domínio, o Message-ID levaria o nome do computador do servidor.
    mensagem["Message-ID"] = make_msgid(domain=settings.email_remetente.rsplit("@", 1)[-1])
    mensagem.set_content(conteudo.em_texto())
    mensagem.add_alternative(conteudo.em_html(), subtype="html")
    mensagem.get_body(("html",)).add_related(
        CABECALHO_PNG, maintype="image", subtype="png", cid="<cabecalho>", disposition="inline"
    )
    mensagem.add_attachment(pdf, maintype="application", subtype="pdf", filename=nome_anexo)

    try:
        with _conectar() as servidor:
            if settings.smtp_seguranca == "starttls":
                servidor.starttls(context=ssl.create_default_context())
            if settings.smtp_usuario:
                servidor.login(settings.smtp_usuario, settings.smtp_senha.get_secret_value())
            servidor.send_message(mensagem)
    except smtplib.SMTPAuthenticationError as exc:
        raise EnvioFalhou("o servidor de e-mail recusou o usuário ou a senha") from exc
    except smtplib.SMTPRecipientsRefused as exc:
        raise EnvioFalhou("o servidor de e-mail recusou o endereço") from exc
    except (smtplib.SMTPException, OSError, ValueError) as exc:
        raise EnvioFalhou("não foi possível falar com o servidor de e-mail") from exc
