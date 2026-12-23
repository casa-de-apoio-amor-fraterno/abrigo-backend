"""O CAAF nos testes: tokens e cadastro de pessoas."""

from datetime import UTC, datetime, timedelta

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

CHAVE = Ed25519PrivateKey.generate()


def cabecalho_token(chave=CHAVE, **mudancas) -> dict[str, str]:
    dados = {
        "iss": "caaf",
        "sub": "7",
        "nome": "Bia",
        "setores": {"abrigo": "geral"},
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        **mudancas,
    }
    return {"Authorization": f"Bearer {jwt.encode(dados, chave, algorithm='EdDSA')}"}


def cabecalho(usuario) -> dict[str, str]:
    """Cabeçalho de quem já tem linha local. Nos testes, a coluna `perfil` só
    serve para dizer qual perfil vai no token."""
    return cabecalho_token(
        sub=str(usuario.caaf_id), nome=usuario.nome, setores={"abrigo": usuario.perfil}
    )


class PessoasDoCaaf:
    """Imita `/api/setores/abrigo/pessoas` do CAAF, só com o que o Abrigo usa.
    `falha` troca a próxima resposta; `perdida`, grava e não responde."""

    def __init__(self) -> None:
        self.pessoas: dict[int, dict] = {}
        self.de_outro_setor: set[int] = set()
        self.chamadas: list[tuple[str, dict | None]] = []
        self.falha: httpx.Response | Exception | None = None
        self.perdida = False

    def request(self, metodo, url, *, headers, json, timeout, follow_redirects):
        self.chamadas.append((metodo, json))
        assert url.startswith("http://127.0.0.1:9/api/setores/abrigo/pessoas")
        assert headers["Authorization"].startswith("Bearer ") and not follow_redirects
        if self.falha is not None:
            falha, self.falha = self.falha, None
            if isinstance(falha, Exception):
                raise falha
            return falha
        fim = url.rsplit("/", 1)[1]
        resposta = self._responder(metodo, int(fim) if fim.isdigit() else None, json)
        if self.perdida:
            self.perdida = False
            raise httpx.ReadTimeout("sem resposta")
        return resposta

    def _responder(self, metodo, id_, dados) -> httpx.Response:
        if id_ is not None and (id_ not in self.pessoas or id_ in self.de_outro_setor):
            return httpx.Response(404)
        if metodo == "GET":
            return httpx.Response(200, json=self.pessoas[id_])
        documento = dados["documento"]
        igual = next(
            (p for p in self.pessoas.values() if documento and p["documento"] == documento), None
        )
        if igual and igual["id"] != id_:
            if id_ is not None and igual["id"] not in self.de_outro_setor:
                return httpx.Response(409, json={"codigo": "documento_repetido"})
            if igual["nome"] != dados["nome"] and not dados["nome_conferido"]:
                return httpx.Response(409, json={"codigo": "nome_diferente"})
            self.de_outro_setor.discard(igual["id"])
            self.pessoas.pop(id_, None)
            return httpx.Response(200, json=igual)
        id_ = id_ or 100 + len(self.chamadas)
        self.pessoas[id_] = {
            "id": id_,
            "tipo": dados["tipo"],
            "nome": dados["nome"],
            "documento": documento,
        }
        return httpx.Response(200, json=self.pessoas[id_])

    def cadastrar_em_outro_setor(self, nome: str, documento: str) -> int:
        self.pessoas[50] = {"id": 50, "tipo": "fisica", "nome": nome, "documento": documento}
        self.de_outro_setor.add(50)
        return 50
