from __future__ import annotations

import hmac
import json
import re
import secrets
import uuid
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import banco
import senhas
from planilha import PlanilhaError, read_spreadsheet

BASE_DIR = Path(__file__).resolve().parent
STORAGE = BASE_DIR / "storage"
STORAGE.mkdir(exist_ok=True)
FRONTEND = BASE_DIR.parent / "frontend"
TOKENS_FILE = BASE_DIR / "tokens.json"

ID_RE = re.compile(r"^[0-9a-f]{32}$")
LOGIN_RE = re.compile(r"[a-z0-9._@-]{3,60}")
Aggregation = Literal["sum", "mean", "count", "min", "max"]

app = FastAPI(title="Teixa&Bea")


class User(BaseModel):
    name: str
    role: Literal["admin", "user"] = "user"
    # Dono gravado nos conjuntos. Contas usam o id, para que ninguém veja os
    # dados de outra pessoa ao se cadastrar com o nome dela.
    owner: str = Field(exclude=True)


class Credentials(BaseModel):
    login: str
    password: str


class Session(BaseModel):
    token: str


@app.exception_handler(banco.BancoIndisponivel)
def database_unavailable(_: Request, exc: banco.BancoIndisponivel) -> JSONResponse:
    print(f"MySQL indisponível: {exc}")
    return JSONResponse(
        {"detail": "O banco de dados está fora do ar. Tente de novo em instantes."},
        status_code=503,
    )


def load_tokens() -> list[dict]:
    if not TOKENS_FILE.exists():
        token = secrets.token_urlsafe(32)
        TOKENS_FILE.write_text(
            json.dumps(
                [{"token": token, "name": "Teixa", "role": "admin"}],
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        print(
            f"\n  Token de acesso criado (guardado em {TOKENS_FILE.name}):\n  {token}\n"
        )
    return json.loads(TOKENS_FILE.read_text(encoding="utf-8"))


AUTH_HEADERS = {"WWW-Authenticate": "Bearer"}


def bearer_token(authorization: str | None = Header(default=None)) -> str:
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Token de acesso ausente.", headers=AUTH_HEADERS)
    return token


def current_user(token: str = Depends(bearer_token)) -> User:
    for entry in load_tokens():
        if hmac.compare_digest(str(entry["token"]).encode(), token.encode()):
            return User(
                name=entry["name"],
                role=entry.get("role", "user"),
                owner=entry["name"],
            )
    account = banco.usuario_da_sessao(token)
    if account:
        return User(name=account["login"], owner=f"conta:{account['id']}")
    raise HTTPException(401, "Token inválido.", headers=AUTH_HEADERS)


def new_session(user_id: int) -> Session:
    token = secrets.token_urlsafe(32)
    banco.criar_sessao(user_id, token)
    return Session(token=token)


@app.post("/api/auth/register", status_code=201)
def register(data: Credentials) -> Session:
    login = data.login.strip().lower()
    if not LOGIN_RE.fullmatch(login):
        raise HTTPException(
            400,
            "O login precisa ter de 3 a 60 caracteres: letras sem acento, "
            "números, ponto, hífen, _ ou @.",
        )
    if not 8 <= len(data.password) <= 128:
        raise HTTPException(400, "A senha precisa ter de 8 a 128 caracteres.")
    try:
        user_id = banco.criar_usuario(login, senhas.gerar_hash(data.password))
    except banco.LoginEmUso as exc:
        raise HTTPException(409, "Esse login já está em uso.") from exc
    return new_session(user_id)


@app.post("/api/auth/login")
def login(data: Credentials) -> Session:
    account = banco.buscar_usuario(data.login.strip().lower())
    stored = account["senha_hash"] if account else senhas.HASH_FALSO
    valid = len(data.password) <= 128 and senhas.conferir(data.password, stored)
    if not account or not valid:
        raise HTTPException(401, "Login ou senha incorretos.")
    return new_session(account["id"])


@app.post("/api/auth/logout")
def logout(token: str = Depends(bearer_token)) -> dict:
    banco.apagar_sessao(token)
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: User = Depends(current_user)) -> User:
    return user


def _csv(dataset_id: str) -> Path:
    if not ID_RE.match(dataset_id):
        raise HTTPException(404, "Conjunto de dados não encontrado.")
    return STORAGE / f"{dataset_id}.csv"


def _meta(dataset_id: str) -> Path:
    return _csv(dataset_id).with_suffix(".json")


def get_meta(dataset_id: str, user: User) -> dict:
    path = _meta(dataset_id)
    if not path.exists():
        raise HTTPException(404, "Conjunto de dados não encontrado.")
    meta = json.loads(path.read_text(encoding="utf-8"))
    if user.role != "admin" and meta.get("owner") != user.owner:
        raise HTTPException(404, "Conjunto de dados não encontrado.")
    return meta


def load_df(dataset_id: str, user: User) -> pd.DataFrame:
    meta = get_meta(dataset_id, user)
    # Sem isto o pandas transformaria de novo em número um CEP como 01310.
    text_columns = {
        c: str for c in meta["columns"] if c not in meta["numeric_columns"]
    }
    return pd.read_csv(
        _csv(dataset_id), dtype=text_columns, keep_default_na=False, na_values=[""]
    )


def _label(value: object) -> str:
    if isinstance(value, float):
        return f"{value:.15g}".replace(".", ",")
    return str(value)


@app.get("/api/datasets")
def list_datasets(user: User = Depends(current_user)) -> list[dict]:
    metas = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in STORAGE.glob("*.json")
    ]
    if user.role != "admin":
        metas = [m for m in metas if m.get("owner") == user.owner]
    return sorted(metas, key=lambda m: m["created_at"], reverse=True)


@app.post("/api/datasets", status_code=201)
def create_dataset(
    file: UploadFile = File(...), user: User = Depends(current_user)
) -> dict:
    try:
        df, sheet, warnings = read_spreadsheet(file.file, file.filename or "")
    except PlanilhaError as exc:
        raise HTTPException(400, str(exc)) from exc
    dataset_id = uuid.uuid4().hex
    meta = {
        "id": dataset_id,
        "owner": user.owner,
        "name": Path(file.filename or "planilha").stem,
        "sheet": sheet,
        "rows": int(len(df)),
        "columns": list(df.columns),
        "numeric_columns": [
            c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])
        ],
        "created_at": pd.Timestamp.now().isoformat(),
    }
    df.to_csv(_csv(dataset_id), index=False)
    _meta(dataset_id).write_text(
        json.dumps(meta, ensure_ascii=False), encoding="utf-8"
    )
    return {**meta, "warnings": warnings}


@app.get("/api/datasets/{dataset_id}/rows")
def dataset_rows(
    dataset_id: str, limit: int = 200, user: User = Depends(current_user)
) -> dict:
    df = load_df(dataset_id, user)
    limit = max(1, min(limit, 1000))
    records = json.loads(
        df.head(limit).to_json(orient="records", date_format="iso")
    )
    return {"columns": list(df.columns), "rows": records, "total": int(len(df))}


class ChartRequest(BaseModel):
    category: str
    value: str
    aggregation: Aggregation = "sum"


@app.post("/api/datasets/{dataset_id}/chart")
def build_chart(
    dataset_id: str, req: ChartRequest, user: User = Depends(current_user)
) -> dict:
    df = load_df(dataset_id, user)
    for col in (req.category, req.value):
        if col not in df.columns:
            raise HTTPException(
                400, f"Coluna '{col}' não existe neste conjunto."
            )
    if req.aggregation != "count" and not pd.api.types.is_numeric_dtype(
        df[req.value]
    ):
        raise HTTPException(400, f"A coluna '{req.value}' não é numérica.")

    data = df.dropna(subset=[req.category])
    grouped = data.groupby(req.category, sort=False)[req.value].agg(
        req.aggregation
    )
    return {
        "labels": [_label(label) for label in grouped.index],
        "values": [
            round(float(v), 4) if pd.notna(v) else 0.0 for v in grouped.values
        ],
        "rows": int(len(data)),
    }


@app.delete("/api/datasets/{dataset_id}")
def delete_dataset(dataset_id: str, user: User = Depends(current_user)) -> dict:
    get_meta(dataset_id, user)
    _csv(dataset_id).unlink(missing_ok=True)
    _meta(dataset_id).unlink(missing_ok=True)
    return {"ok": True}


@app.get("/", include_in_schema=False)
def home() -> RedirectResponse:
    return RedirectResponse("/login.html")


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
