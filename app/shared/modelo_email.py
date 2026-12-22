"""Monta o e-mail em HTML e em texto puro a partir do mesmo conteúdo.

O desenho fica em `emails/modelo.mjml`, que explica como gerar o `modelo.html`.
"""

import re
from dataclasses import dataclass, field
from html import escape
from pathlib import Path
from string import Template

_PASTA = Path(__file__).parent / "emails"
_ANTES, _LINHA, _DEPOIS = (
    Template(parte)
    for parte in re.split(r"<!-- /?linha -->", (_PASTA / "modelo.html").read_text(encoding="utf-8"))
)
# Vai dentro da mensagem: nada é buscado na internet quando ela é aberta.
CABECALHO_PNG = (_PASTA / "cabecalho.png").read_bytes()

_ASSINATURA = "Casa de Apoio Amor Fraterno\nAbrigo: (42) 3522-7765\n"


@dataclass(frozen=True)
class Conteudo:
    assunto: str
    # Linha acima do título: de que serviço é o e-mail.
    secao: str
    titulo: str
    texto: str
    # O que está anexado e o que fazer com ele.
    anexo: str
    aviso: str
    # Quadro de resumo: (rótulo, valor).
    linhas: list[tuple[str, str]] = field(default_factory=list)

    def em_texto(self) -> str:
        resumo = "\n".join(f"{rotulo}: {valor}" for rotulo, valor in self.linhas)
        partes = (self.titulo, self.texto, resumo, self.anexo, self.aviso, _ASSINATURA)
        return "\n\n".join(parte for parte in partes if parte)

    def em_html(self) -> str:
        campos = {
            "secao": escape(self.secao),
            "titulo": escape(self.titulo),
            "previa": escape(self.texto),
            "texto": escape(self.texto),
            "anexo": escape(self.anexo),
            "aviso": escape(self.aviso),
        }
        linhas = (
            _LINHA.substitute(rotulo=escape(rotulo), valor=escape(valor))
            for rotulo, valor in self.linhas
        )
        return _ANTES.substitute(campos) + "".join(linhas) + _DEPOIS.substitute(campos)
