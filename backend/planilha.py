"""Leitura de planilhas (.xlsx, .xls, .csv), inclusive no formato brasileiro."""

from __future__ import annotations

import csv
import io
import re
from collections import Counter
from pathlib import Path
from typing import BinaryIO, Literal

import pandas as pd

Style = Literal["br", "us"]

SEPARATORS = ";\t|,"
EMPTY = {"", "-", "–", "—", "n/a", "n/d", "nd", "na", "nan", "null", "none"}
SPACES_RE = re.compile(r"[\s\u00a0\u202f]+")
MONEY_RE = re.compile(r"(R\$|US\$|\$|€)", re.IGNORECASE)
NUMBER_RE = {
    "br": re.compile(r"(\d+|\d{1,3}(\.\d{3})+)(,\d+)?"),
    "us": re.compile(r"(\d+|\d{1,3}(,\d{3})+)(\.\d+)?"),
}
# "1.234" ou "1,234": pode ser mil e duzentos ou um vírgula dois.
AMBIGUOUS_RE = re.compile(r"[1-9]\d{0,2}[.,]\d{3}")
# 01310, 007: código, CEP ou CPF, em que o zero à esquerda importa.
CODE_RE = re.compile(r"0\d+")
MAX_DIGITS = 15  # acima disso um número de ponto flutuante perde dígitos


class PlanilhaError(ValueError):
    """Erro de leitura com mensagem pronta para mostrar na tela."""


def _is_empty(value: object) -> bool:
    if isinstance(value, str):
        return SPACES_RE.sub("", value).lower() in EMPTY
    return bool(pd.isna(value))


def _bare(text: str) -> tuple[str, bool]:
    """Tira moeda, porcentagem, espaços e sinal. Devolve (dígitos, negativo)."""
    text = SPACES_RE.sub("", text).replace("−", "-")
    text, money = MONEY_RE.subn("", text, count=1)
    text = text.removesuffix("%")
    negative = False
    if text.startswith("(") and text.endswith(")"):
        text, negative = text[1:-1], True
    elif text.startswith("-"):
        text, negative = text[1:], True
    elif text.startswith("+"):
        text = text[1:]
    if money and text == "" and negative:  # "R$ -" é zero no formato contábil
        return "0", False
    return text, negative


def _possible_styles(bare: str) -> set[Style]:
    return {s for s, regex in NUMBER_RE.items() if regex.fullmatch(bare)}


def _to_number(bare: str, negative: bool, style: Style) -> int | float:
    thousands, decimal = (".", ",") if style == "br" else (",", ".")
    plain = bare.replace(thousands, "").replace(decimal, ".")
    number = float(plain) if "." in plain else int(plain)
    return -number if negative else number


def _column_style(bares: list[str]) -> Style | None:
    """Formato que os próprios valores da coluna comprovam, se houver."""
    seen = [
        styles for b in bares if len(styles := _possible_styles(b)) == 1
    ]
    found = set().union(*seen)
    return found.pop() if len(found) == 1 else None


def convert_numbers(
    df: pd.DataFrame, default: Style
) -> tuple[pd.DataFrame, list[str]]:
    """Converte em número as colunas de texto que só têm números.

    Uma coluna com algum valor que não é número continua como texto, e isso
    vira um aviso: nenhum dado é descartado em silêncio.
    """
    df = df.copy()
    warnings: list[str] = []
    texts: dict[str, dict[object, tuple[str, bool]]] = {}

    for col in df.columns:
        if df[col].dtype.kind in "biufM":
            continue
        filled = {i: v for i, v in df[col].items() if not _is_empty(v)}
        strings = {i: _bare(v) for i, v in filled.items() if isinstance(v, str)}
        numbers = {
            i
            for i, v in filled.items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
        bares = [b for b, _ in strings.values()]
        if any(CODE_RE.fullmatch(b) for b in bares) or any(
            sum(ch.isdigit() for ch in b) > MAX_DIGITS for b in bares
        ):
            continue
        bad = [
            i
            for i in filled
            if i not in numbers
            and (i not in strings or not _possible_styles(strings[i][0]))
        ]
        good = len(filled) - len(bad)
        if bad:
            if good > len(bad):
                warnings.append(
                    f"A coluna “{col}” ficou como texto porque nem tudo nela é "
                    f"número (por exemplo: “{str(filled[bad[0]])[:40]}”). Corrija "
                    "na planilha e importe de novo para usá-la nos gráficos."
                )
            continue
        if filled:
            texts[col] = strings

    evidence = {
        col: _column_style([b for b, _ in strings.values()])
        for col, strings in texts.items()
    }
    votes = Counter(s for s in evidence.values() if s)
    if votes["br"] != votes["us"]:
        default = "br" if votes["br"] > votes["us"] else "us"

    for col, strings in texts.items():
        style = evidence[col] or default
        if any(style not in _possible_styles(b) for b, _ in strings.values()):
            warnings.append(
                f"A coluna “{col}” ficou como texto porque mistura formatos de "
                "número (como 1.234,56 e 1,234.56)."
            )
            continue
        guess = next(
            (t for t in strings.values() if AMBIGUOUS_RE.fullmatch(t[0])), None
        )
        if guess and not evidence[col] and not votes:
            value = _to_number(guess[0], False, style)
            shown = f"{value}".replace(".", ",")
            warnings.append(
                f"Na coluna “{col}”, “{guess[0]}” foi lido como {shown}. "
                "Confira se é isso mesmo."
            )
        df[col] = pd.to_numeric(
            pd.Series(
                [
                    _to_number(*strings[i], style)
                    if i in strings
                    else (None if _is_empty(v) else v)
                    for i, v in df[col].items()
                ],
                index=df.index,
                dtype=object,
            )
        )
    return df, warnings


def _decode(raw: bytes) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        # O Excel em português salva CSV em Windows-1252.
        return raw.decode("cp1252", errors="replace")


def _parse_csv(text: str, sep: str) -> list[tuple[int, list[str]]]:
    """Linhas não vazias do CSV, cada uma com o número da linha no arquivo."""
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep)
    return [
        (reader.line_num, row) for row in reader if any(cell.strip() for cell in row)
    ]


def _find_separator(text: str) -> str:
    """Separador com que mais linhas têm o mesmo número de colunas do cabeçalho."""
    sample = "\n".join(text.splitlines()[:50])

    def score(sep: str) -> tuple[float, int]:
        widths = [len(row) for _, row in _parse_csv(sample, sep)]
        if not widths or widths[0] < 2:
            return (0, 0)
        return (widths.count(widths[0]) / len(widths), widths[0])

    return max(SEPARATORS, key=score)


def _read_csv(raw: bytes) -> tuple[pd.DataFrame, Style]:
    text = _decode(raw)
    first, _, rest = text.partition("\n")
    if hint := re.fullmatch(r"sep=(.)\s*", first, re.IGNORECASE):
        sep, text = hint[1], rest
    else:
        sep = _find_separator(text)

    rows = _parse_csv(text, sep)
    if not rows:
        raise PlanilhaError("O arquivo está vazio.")
    header = rows[0][1]
    width = len(header)
    records = []
    for line, row in rows[1:]:
        if any(cell.strip() for cell in row[width:]):
            raise PlanilhaError(
                f"A linha {line} tem {len(row)} colunas, mas o cabeçalho tem "
                f"{width}. A primeira linha do arquivo precisa ter os nomes de "
                "todas as colunas."
            )
        cells = [cell if cell.strip() else None for cell in row[:width]]
        records.append(cells + [None] * (width - len(cells)))
    df = pd.DataFrame(records, columns=range(width), dtype=object)
    df.columns = header
    return df, "us" if sep == "," else "br"


def _read_excel(raw: bytes) -> tuple[pd.DataFrame, str]:
    try:
        excel = pd.ExcelFile(io.BytesIO(raw))
        sheet = str(excel.sheet_names[0])
        # Com dtype=object o texto "01310" não perde o zero à esquerda.
        df = pd.read_excel(
            excel,
            sheet_name=sheet,
            dtype=object,
            keep_default_na=False,
            na_values=[""],
        )
        return df.infer_objects(), sheet
    except Exception as exc:
        raise PlanilhaError(
            "Não foi possível abrir este arquivo do Excel. Ele pode estar "
            "corrompido, protegido por senha ou não ser um Excel de verdade. "
            "Abra no Excel, salve como .xlsx e tente de novo."
        ) from exc


def _unique_names(columns: list[object]) -> list[str]:
    names: list[str] = []
    for position, column in enumerate(columns, start=1):
        base = str(column).strip() or f"Coluna {position}"
        name, n = base, 2
        while name in names:
            name, n = f"{base} ({n})", n + 1
        names.append(name)
    return names


def read_spreadsheet(
    file: BinaryIO, filename: str
) -> tuple[pd.DataFrame, str, list[str]]:
    """Devolve (dados, nome da aba, avisos)."""
    suffix = Path(filename).suffix.lower()
    if suffix not in (".xlsx", ".xlsm", ".xls", ".csv"):
        raise PlanilhaError("Envie um arquivo .xlsx, .xls ou .csv.")
    raw = file.read()
    if not raw:
        raise PlanilhaError("O arquivo está vazio.")

    if suffix == ".csv":
        sheet = filename
        try:
            df, default = _read_csv(raw)
        except (csv.Error, UnicodeDecodeError) as exc:
            raise PlanilhaError(
                "Não foi possível ler este CSV. Abra no Excel, salve como .xlsx "
                "e tente de novo."
            ) from exc
    else:
        df, sheet = _read_excel(raw)
        default = "br"

    df.columns = _unique_names(list(df.columns))
    df = df.dropna(how="all").dropna(axis=1, how="all")
    if df.empty:
        raise PlanilhaError(
            "A planilha não tem dados. Só a primeira aba é lida, e a primeira "
            "linha precisa ter os nomes das colunas."
        )
    df, warnings = convert_numbers(df, default)
    return df, sheet, warnings
