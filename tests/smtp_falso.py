"""Servidor SMTP de mentira, só na máquina local: guarda as mensagens e não
entrega nada. Também roda sozinho, para olhar as telas:

    python -m tests.smtp_falso 1025
"""

import socketserver
import sys
import threading
from email import message_from_bytes, policy
from email.message import EmailMessage
from typing import Self


class ServidorFalso(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, porta: int = 0) -> None:
        super().__init__(("127.0.0.1", porta), _Sessao)
        # (endereço da entrega, mensagem)
        self.recebidas: list[tuple[str, EmailMessage]] = []
        self.recusar: set[str] = set()

    @property
    def porta(self) -> int:
        return self.server_address[1]

    def __enter__(self) -> Self:
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_: object) -> None:
        self.shutdown()
        self.server_close()


class _Sessao(socketserver.StreamRequestHandler):
    server: ServidorFalso

    def _responder(self, linha: str) -> None:
        self.wfile.write(f"{linha}\r\n".encode())

    def _ler_dados(self) -> bytes:
        linhas = []
        while (linha := self.rfile.readline()) not in (b".\r\n", b""):
            linhas.append(linha[1:] if linha.startswith(b"..") else linha)
        return b"".join(linhas)

    def handle(self) -> None:
        destinos: list[str] = []
        self._responder("220 falso")
        while linha := self.rfile.readline().decode().strip():
            comando = linha.upper()
            if comando.startswith("RCPT TO:"):
                endereco = linha[8:].strip().strip("<>")
                if endereco in self.server.recusar:
                    self._responder("550 recusado")
                    continue
                destinos.append(endereco)
            elif comando == "DATA":
                self._responder("354 pode mandar")
                mensagem = message_from_bytes(self._ler_dados(), policy=policy.default)
                self.server.recebidas += [(d, mensagem) for d in destinos]
                print(f"Mensagem recebida: {mensagem['Subject']}")
                destinos = []
            elif comando == "QUIT":
                self._responder("221 tchau")
                return
            self._responder("250 ok")


if __name__ == "__main__":
    with ServidorFalso(int(sys.argv[1])) as servidor:
        print(f"Ouvindo em 127.0.0.1:{servidor.porta}", flush=True)
        threading.Event().wait()
