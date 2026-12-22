"""Hash de senhas com scrypt: a senha em si nunca é guardada."""

import hashlib
import hmac
import secrets

N, R, P = 2**14, 8, 5


def _scrypt(senha: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(senha.encode(), salt=salt, n=n, r=r, p=p, dklen=32)


def gerar_hash(senha: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${N}${R}${P}${salt.hex()}${_scrypt(senha, salt, N, R, P).hex()}"


def conferir(senha: str, guardado: str) -> bool:
    _, n, r, p, salt, esperado = guardado.split("$")
    calculado = _scrypt(senha, bytes.fromhex(salt), int(n), int(r), int(p))
    return hmac.compare_digest(calculado.hex(), esperado)


# Conferido quando o login não existe, para a resposta demorar o mesmo tempo.
HASH_FALSO = gerar_hash(secrets.token_hex(16))
