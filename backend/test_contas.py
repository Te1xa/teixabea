import json

import pytest
from fastapi.testclient import TestClient

import banco
import main
import senhas

ANA = {"login": "Ana", "password": "senha-da-ana"}


@pytest.fixture
def db(monkeypatch, tmp_path):
    """Troca o MySQL por dicionários, com as mesmas funções de banco.py."""
    users, sessions = {}, {}

    def criar_usuario(login, senha_hash):
        if login in users:
            raise banco.LoginEmUso(login)
        users[login] = {"id": len(users) + 1, "login": login, "senha_hash": senha_hash}
        return users[login]["id"]

    monkeypatch.setattr(banco, "criar_usuario", criar_usuario)
    monkeypatch.setattr(banco, "buscar_usuario", users.get)
    monkeypatch.setattr(
        banco, "criar_sessao", lambda uid, token: sessions.update({token: uid})
    )
    monkeypatch.setattr(
        banco,
        "usuario_da_sessao",
        lambda token: next(
            (u for u in users.values() if u["id"] == sessions.get(token)), None
        ),
    )
    monkeypatch.setattr(banco, "apagar_sessao", lambda t: sessions.pop(t, None))
    tokens = tmp_path / "tokens.json"
    tokens.write_text(
        json.dumps([{"token": "chefe", "name": "ana", "role": "admin"}]), "utf-8"
    )
    monkeypatch.setattr(main, "TOKENS_FILE", tokens)
    storage = tmp_path / "storage"
    storage.mkdir()
    monkeypatch.setattr(main, "STORAGE", storage)
    return users


@pytest.fixture
def client(db):
    return TestClient(main.app)


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_register_stores_only_a_hash(client, db):
    res = client.post("/api/auth/register", json=ANA)
    assert res.status_code == 201
    assert ANA["password"] not in db["ana"]["senha_hash"]
    me = client.get("/api/auth/me", headers=auth(res.json()["token"]))
    assert me.json() == {"name": "ana", "role": "user"}


def test_each_login_creates_a_new_token_and_logout_ends_it(client):
    client.post("/api/auth/register", json=ANA)
    first, second = (
        client.post("/api/auth/login", json=ANA).json()["token"] for _ in range(2)
    )
    assert first != second
    client.post("/api/auth/logout", headers=auth(first))
    assert client.get("/api/auth/me", headers=auth(first)).status_code == 401
    assert client.get("/api/auth/me", headers=auth(second)).status_code == 200


def test_login_does_not_reveal_which_part_is_wrong(client):
    client.post("/api/auth/register", json=ANA)
    wrong_password = client.post("/api/auth/login", json={**ANA, "password": "x"})
    unknown = client.post("/api/auth/login", json={**ANA, "login": "bia"})
    assert wrong_password.status_code == unknown.status_code == 401
    assert wrong_password.json() == unknown.json()


def test_login_is_unique_ignoring_case(client):
    client.post("/api/auth/register", json=ANA)
    assert (
        client.post("/api/auth/register", json={**ANA, "login": "ANA"}).status_code
        == 409
    )


@pytest.mark.parametrize(
    "bad", [{"login": "ab"}, {"login": "a b c"}, {"password": "curta"}]
)
def test_invalid_registration(client, bad):
    assert client.post("/api/auth/register", json={**ANA, **bad}).status_code == 400


def test_accounts_only_see_their_own_data(client):
    # O dono do token também se chama "ana": o nome igual não pode dar acesso.
    ana = client.post("/api/auth/register", json=ANA).json()["token"]
    bia = client.post("/api/auth/register", json={**ANA, "login": "bia"}).json()["token"]
    ids = {}
    for who in ("chefe", ana, bia):
        res = client.post(
            "/api/datasets",
            headers=auth(who),
            files={"file": ("a.csv", "Item;Valor\nx;1\n")},
        )
        ids[who] = res.json()["id"]

    def visible(who):
        rows = client.get("/api/datasets", headers=auth(who)).json()
        return {d["id"] for d in rows}

    assert visible(ana) == {ids[ana]}
    assert visible(bia) == {ids[bia]}
    assert visible("chefe") == set(ids.values())
    assert (
        client.get(f"/api/datasets/{ids[ana]}/rows", headers=auth(bia)).status_code
        == 404
    )


def test_database_down_is_explained_and_admin_token_still_works(client, monkeypatch):
    def down(*_):
        raise banco.BancoIndisponivel("desligado")

    monkeypatch.setattr(banco, "buscar_usuario", down)
    monkeypatch.setattr(banco, "usuario_da_sessao", down)
    res = client.post("/api/auth/login", json=ANA)
    assert res.status_code == 503 and "banco de dados" in res.json()["detail"]
    assert client.get("/api/auth/me", headers=auth("chefe")).status_code == 200


def test_password_hash():
    saved = senhas.gerar_hash("çãé 123456")
    assert senhas.conferir("çãé 123456", saved)
    assert not senhas.conferir("outra", saved)
