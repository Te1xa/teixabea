"""Contas e sessões no MySQL. A configuração vem de backend/.env."""

from __future__ import annotations

import hashlib
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pymysql
from dotenv import load_dotenv
from pymysql.cursors import DictCursor

ENV_FILE = Path(__file__).resolve().parent / ".env"
SESSION_DAYS = 7

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS usuarios (
        id INT UNSIGNED NOT NULL AUTO_INCREMENT PRIMARY KEY,
        login VARCHAR(60) NOT NULL UNIQUE,
        senha_hash VARCHAR(255) NOT NULL,
        criado_em DATETIME NOT NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS sessoes (
        token_hash CHAR(64) NOT NULL PRIMARY KEY,
        usuario_id INT UNSIGNED NOT NULL,
        criado_em DATETIME NOT NULL,
        expira_em DATETIME NOT NULL,
        INDEX (expira_em),
        FOREIGN KEY (usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
)


class BancoIndisponivel(Exception):
    """O MySQL está desligado ou ainda não foi configurado."""


class LoginEmUso(Exception):
    pass


@contextmanager
def _cursor() -> Iterator[DictCursor]:
    load_dotenv(ENV_FILE)
    password = os.getenv("MYSQL_PASSWORD")
    if not password:
        raise BancoIndisponivel("MYSQL_PASSWORD não está definida.")
    try:
        conn = pymysql.connect(
            host=os.getenv("MYSQL_HOST", "127.0.0.1"),
            port=int(os.getenv("MYSQL_PORT", "3306")),
            user=os.getenv("MYSQL_USER", "teixabea"),
            password=password,
            database=os.getenv("MYSQL_DATABASE", "teixabea"),
            charset="utf8mb4",
            connect_timeout=5,
            cursorclass=DictCursor,
        )
    except pymysql.err.OperationalError as exc:
        raise BancoIndisponivel(str(exc)) from exc
    try:
        with conn.cursor() as cur:
            yield cur
        conn.commit()
    finally:
        conn.close()


def _hash_token(token: str) -> str:
    # O token é longo e aleatório, então um SHA-256 basta para guardá-lo.
    return hashlib.sha256(token.encode()).hexdigest()


def criar_usuario(login: str, senha_hash: str) -> int:
    with _cursor() as cur:
        try:
            cur.execute(
                "INSERT INTO usuarios (login, senha_hash, criado_em) "
                "VALUES (%s, %s, UTC_TIMESTAMP())",
                (login, senha_hash),
            )
        except pymysql.err.IntegrityError as exc:
            raise LoginEmUso(login) from exc
        return cur.lastrowid


def buscar_usuario(login: str) -> dict | None:
    with _cursor() as cur:
        cur.execute(
            "SELECT id, login, senha_hash FROM usuarios WHERE login = %s", (login,)
        )
        return cur.fetchone()


def criar_sessao(usuario_id: int, token: str) -> None:
    with _cursor() as cur:
        cur.execute("DELETE FROM sessoes WHERE expira_em <= UTC_TIMESTAMP()")
        cur.execute(
            "INSERT INTO sessoes (token_hash, usuario_id, criado_em, expira_em) "
            "VALUES (%s, %s, UTC_TIMESTAMP(), "
            "DATE_ADD(UTC_TIMESTAMP(), INTERVAL %s DAY))",
            (_hash_token(token), usuario_id, SESSION_DAYS),
        )


def usuario_da_sessao(token: str) -> dict | None:
    with _cursor() as cur:
        cur.execute(
            "SELECT u.id, u.login FROM sessoes s "
            "JOIN usuarios u ON u.id = s.usuario_id "
            "WHERE s.token_hash = %s AND s.expira_em > UTC_TIMESTAMP()",
            (_hash_token(token),),
        )
        return cur.fetchone()


def apagar_sessao(token: str) -> None:
    with _cursor() as cur:
        cur.execute(
            "DELETE FROM sessoes WHERE token_hash = %s", (_hash_token(token),)
        )
