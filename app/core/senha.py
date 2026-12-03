"""Regras de senha forte, usadas na troca de senha e no cadastro/redefinição
de usuários (ver app/features/auth e app/features/usuarios).

O legado aceitava qualquer coisa — inclusive senha igual ao login (ex.:
`cinthia`/`cinthia`, ver usuario.legacy.md).
"""

TAMANHO_MINIMO = 8
TAMANHO_MAXIMO = 64  # bcrypt só considera os primeiros 72 bytes

# Senhas óbvias que passariam nas regras de composição (letras + números).
_COMUNS = frozenset(
    {
        "abc12345", "abc123456", "senha123", "senha1234", "senha@123", "password1",
        "password123", "qwerty123", "qwerty1234", "mudar123", "mudar@123", "admin123",
        "admin1234", "abrigo123", "abrigo2020", "abrigo2021", "abrigo2022", "abrigo2023",
        "abrigo2024", "abrigo2025", "abrigo2026", "casa1234", "casa12345", "amor1234",
        "bazar123", "teste123", "teste1234", "brasil123", "iloveyou1", "a1234567",
        "a12345678", "aa123456", "1q2w3e4r", "1qaz2wsx", "q1w2e3r4",
    }
)


class SenhaFraca(ValueError):
    """A mensagem é pensada para ser exibida direto ao usuário."""


def validar_senha_forte(senha: str, login: str | None = None) -> None:
    if len(senha) < TAMANHO_MINIMO:
        raise SenhaFraca(f"A senha precisa ter pelo menos {TAMANHO_MINIMO} caracteres.")
    if len(senha) > TAMANHO_MAXIMO:
        raise SenhaFraca(f"A senha pode ter no máximo {TAMANHO_MAXIMO} caracteres.")
    if not any(c.isalpha() for c in senha) or not any(c.isdigit() for c in senha):
        raise SenhaFraca("A senha precisa misturar letras e números.")
    if len(set(senha.lower())) <= 3:
        raise SenhaFraca("A senha tem caracteres repetidos demais.")

    minuscula = senha.lower()
    if minuscula in _COMUNS:
        raise SenhaFraca("Essa senha é muito comum. Escolha outra.")
    if login and len(login) >= 3 and login.lower() in minuscula:
        raise SenhaFraca("A senha não pode conter o nome de usuário.")
