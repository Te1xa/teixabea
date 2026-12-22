"""Cria o banco do site no MySQL. Pode ser executado de novo sem perder contas.

Pede a senha do root no terminal (ela não é guardada), cria um usuário só para
o site, com senha aleatória, e grava essa senha em backend/.env.
"""

import secrets
import sys
from getpass import getpass

import pymysql
from dotenv import dotenv_values

from banco import ENV_FILE, SCHEMA

DATABASE = USER = "teixabea"


def main() -> None:
    config = {
        "MYSQL_HOST": "127.0.0.1",
        "MYSQL_PORT": "3306",
        "MYSQL_USER": USER,
        "MYSQL_DATABASE": DATABASE,
        **dotenv_values(ENV_FILE),
    }
    config["MYSQL_PASSWORD"] = config.get("MYSQL_PASSWORD") or secrets.token_urlsafe(24)
    if (config["MYSQL_USER"], config["MYSQL_DATABASE"]) != (USER, DATABASE):
        sys.exit("O .env usa outro usuário ou banco; crie-os manualmente.")

    root_password = getpass("Senha do root do MySQL (não aparece ao digitar): ")
    try:
        conn = pymysql.connect(
            host=config["MYSQL_HOST"],
            port=int(config["MYSQL_PORT"]),
            user="root",
            password=root_password,
            charset="utf8mb4",
            connect_timeout=5,
        )
    except pymysql.err.OperationalError as exc:
        sys.exit(f"Não consegui entrar no MySQL: {exc}")

    try:
        with conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS {DATABASE} CHARACTER SET utf8mb4"
            )
            for host in ("localhost", "127.0.0.1"):
                account = (USER, host, config["MYSQL_PASSWORD"])
                cur.execute("CREATE USER IF NOT EXISTS %s@%s IDENTIFIED BY %s", account)
                cur.execute("ALTER USER %s@%s IDENTIFIED BY %s", account)
                cur.execute(
                    "GRANT SELECT, INSERT, UPDATE, DELETE "
                    f"ON {DATABASE}.* TO %s@%s",
                    (USER, host),
                )
            cur.execute(f"USE {DATABASE}")
            for statement in SCHEMA:
                cur.execute(statement)
        conn.commit()
    finally:
        conn.close()

    ENV_FILE.write_text(
        "".join(f"{key}={value}\n" for key, value in config.items()),
        encoding="utf-8",
    )
    print("Banco 'teixabea' pronto. Agora reinicie o site.")


if __name__ == "__main__":
    main()
