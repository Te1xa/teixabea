from __future__ import annotations

import hmac
import json
import re
import secrets
import uuid
from pathlib import Path
from typing import Literal

import pandas as pd
from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

BASE_DIR = Path(__file__).resolve().parent
STORAGE = BASE_DIR / "storage"
STORAGE.mkdir(exist_ok=True)
FRONTEND = BASE_DIR.parent / "frontend"
TOKENS_FILE = BASE_DIR / "tokens.json"

ID_RE = re.compile(r"^[0-9a-f]{32}$")
Aggregation = Literal["sum", "mean", "count", "min", "max"]

app = FastAPI(title="Teixa&Bea")


class User(BaseModel):
    name: str
    role: Literal["admin", "user"] = "user"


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


def current_user(authorization: str | None = Header(default=None)) -> User:
    scheme, _, token = (authorization or "").partition(" ")
    token = token.strip()
    headers = {"WWW-Authenticate": "Bearer"}
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Token de acesso ausente.", headers=headers)
    for entry in load_tokens():
        if hmac.compare_digest(str(entry["token"]).encode(), token.encode()):
            return User(name=entry["name"], role=entry.get("role", "user"))
    raise HTTPException(401, "Token inválido.", headers=headers)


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
    if user.role != "admin" and meta.get("owner") != user.name:
        raise HTTPException(404, "Conjunto de dados não encontrado.")
    return meta


def load_df(dataset_id: str, user: User) -> pd.DataFrame:
    get_meta(dataset_id, user)
    return pd.read_csv(_csv(dataset_id))


def read_upload(file: UploadFile) -> tuple[pd.DataFrame, str]:
    filename = file.filename or "planilha"
    suffix = Path(filename).suffix.lower()
    try:
        if suffix in (".xlsx", ".xlsm", ".xls"):
            excel = pd.ExcelFile(file.file)
            sheet = str(excel.sheet_names[0])
            df = excel.parse(sheet)
        elif suffix == ".csv":
            df = pd.read_csv(file.file, sep=None, engine="python")
            sheet = filename
        else:
            raise HTTPException(400, "Envie um arquivo .xlsx, .xls ou .csv.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            400, f"Não foi possível ler a planilha: {exc}"
        ) from exc

    df = df.dropna(how="all").dropna(axis=1, how="all")
    df.columns = [str(c).strip() for c in df.columns]
    if df.empty:
        raise HTTPException(400, "A planilha não tem dados.")
    return df, sheet


@app.get("/api/datasets")
def list_datasets(user: User = Depends(current_user)) -> list[dict]:
    metas = [
        json.loads(p.read_text(encoding="utf-8"))
        for p in STORAGE.glob("*.json")
    ]
    if user.role != "admin":
        metas = [m for m in metas if m.get("owner") == user.name]
    return sorted(metas, key=lambda m: m["created_at"], reverse=True)


@app.post("/api/datasets", status_code=201)
def create_dataset(
    file: UploadFile = File(...), user: User = Depends(current_user)
) -> dict:
    df, sheet = read_upload(file)
    dataset_id = uuid.uuid4().hex
    meta = {
        "id": dataset_id,
        "owner": user.name,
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
    return meta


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
        "labels": [str(label) for label in grouped.index],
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
