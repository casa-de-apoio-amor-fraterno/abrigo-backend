import re


def so_digitos(valor: str | None) -> str:
    return "".join(c for c in (valor or "") if c in "0123456789")


def cpf_valido(cpf: str) -> bool:
    """Confere os dois dígitos verificadores de um CPF já sem pontuação."""
    if len(cpf) != 11 or not cpf.isdigit() or cpf == cpf[0] * 11:
        return False
    for tamanho in (9, 10):
        soma = sum(int(cpf[i]) * (tamanho + 1 - i) for i in range(tamanho))
        if soma * 10 % 11 % 10 != int(cpf[tamanho]):
            return False
    return True


def sem_pontuacao(cpf: str | None) -> str | None:
    """O CPF como fica no banco: a coluna só comporta os 11 números."""
    return re.sub(r"[\s.\-/]", "", cpf or "") or None
