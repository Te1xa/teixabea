import io

import pandas as pd
import pytest
from fastapi.testclient import TestClient

import main
from planilha import PlanilhaError, read_spreadsheet


def read_csv(text: str, encoding: str = "utf-8"):
    df, _, warnings = read_spreadsheet(io.BytesIO(text.encode(encoding)), "a.csv")
    return df, warnings


def column(*values: str, sep: str = ";"):
    text = f"Item{sep}Valor\n" + "".join(f'x{sep}"{v}"\n' for v in values)
    df, warnings = read_csv(text)
    return df["Valor"].tolist(), warnings


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.234,56", 1234.56),
        ("1.234.567", 1234567),
        ("0,500", 0.5),
        ("R$ 1.234,56", 1234.56),
        ("R$\u00a010,00", 10),
        ("-R$ 10,50", -10.5),
        ("R$ -10,50", -10.5),
        ("(10,50)", -10.5),
        ("R$ -", 0),
        ("12,5%", 12.5),
        ("1,234.56", 1234.56),
        ("2024", 2024),
    ],
)
def test_number_formats(text, expected):
    assert column(text) == ([expected], [])


def test_ambiguous_number_uses_the_other_values():
    assert column("1.234", "10,5") == ([1234, 10.5], [])
    assert column("1.234", "10.5", sep=",") == ([1.234, 10.5], [])


def test_ambiguous_number_alone_warns():
    values, warnings = column("1.234")
    assert values == [1234]
    assert "1.234" in warnings[0]
    assert column("1.234", sep=",")[0] == [1.234]


def test_dash_is_blank_in_a_number_column():
    values, warnings = column("10,5", "-")
    assert values[0] == 10.5 and pd.isna(values[1])
    assert warnings == []


@pytest.mark.parametrize(
    "text", ["01310", "123.456.789-01", "05/03/2024", "35240112345678000190"]
)
def test_codes_and_dates_stay_text(text):
    assert column(text) == ([text], [])


def test_text_among_numbers_keeps_everything_and_warns():
    values, warnings = column("10,5", "20", "a combinar")
    assert values == ["10,5", "20", "a combinar"]
    assert "a combinar" in warnings[0]


def test_mixed_styles_warn():
    values, warnings = column("1.234,56", "1,234.56")
    assert values == ["1.234,56", "1,234.56"]
    assert "mistura" in warnings[0]


def test_windows_encoding_and_single_column():
    df, _ = read_csv("Preço\n1\n2\n", "cp1252")
    assert df["Preço"].tolist() == [1, 2]


def test_google_sheets_export():
    df, _ = read_csv('Mês,Valor\nJan,"1234,56"\n')
    assert df["Valor"].tolist() == [1234.56]


def test_repeated_column_names():
    df, _ = read_csv("Valor;Valor ;\n1;2;3\n")
    assert list(df.columns) == ["Valor", "Valor (2)", "Coluna 3"]


@pytest.mark.parametrize(
    ("raw", "name", "message"),
    [
        (b"", "a.csv", "vazio"),
        (b"a;b\n", "a.csv", "não tem dados"),
        (b"a;b\n1;2\n1;2;3\n", "a.csv", "linha 3"),
        (b"<html>", "a.xlsx", "Excel"),
        (b"x", "a.pdf", ".xlsx"),
    ],
)
def test_errors_are_readable(raw, name, message):
    with pytest.raises(PlanilhaError, match=message):
        read_spreadsheet(io.BytesIO(raw), name)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "STORAGE", tmp_path)
    user = main.User(name="Ana", owner="Ana")
    main.app.dependency_overrides[main.current_user] = lambda: user
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_import_excel_and_build_chart(client):
    buffer = io.BytesIO()
    pd.DataFrame(
        {
            "CEP": ["01310", "04500", "01310"],
            "Peso": ["1,5", "2,5", "1,5"],
            "Valor": ["R$ 1.000,50", 10, "R$ 0,50"],
        }
    ).to_excel(buffer, index=False)
    res = client.post("/api/datasets", files={"file": ("a.xlsx", buffer.getvalue())})
    assert res.status_code == 201
    meta = res.json()
    assert meta["numeric_columns"] == ["Peso", "Valor"]
    assert meta["warnings"] == []

    url = f"/api/datasets/{meta['id']}/chart"
    chart = client.post(url, json={"category": "CEP", "value": "Valor"}).json()
    assert (chart["labels"], chart["values"]) == (["01310", "04500"], [1001, 10])
    chart = client.post(url, json={"category": "Peso", "value": "Valor"}).json()
    assert chart["labels"] == ["1,5", "2,5"]


def test_import_error_reaches_the_screen(client):
    res = client.post("/api/datasets", files={"file": ("a.xlsx", b"<html>")})
    assert res.status_code == 400
    assert "salve como .xlsx" in res.json()["detail"]
