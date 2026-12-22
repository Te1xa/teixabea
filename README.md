# Teixa&Bea

Envie uma planilha Excel e gere gráficos de barras, linhas ou setores.

- **Front-end:** HTML + CSS + TypeScript (SVG puro, sem bibliotecas)
- **Back-end:** Python, FastAPI e pandas

## Estrutura

```
teixabea/
├── package.json            # build do TypeScript
├── backend/
│   ├── main.py             # API + serve o front-end
│   ├── banco.py            # contas e sessões no MySQL
│   ├── criar_banco.py      # cria o banco (rodar uma vez)
│   ├── senhas.py           # hash das senhas
│   ├── test_contas.py      # testes de cadastro e login
│   ├── planilha.py         # leitura de Excel/CSV e números brasileiros
│   ├── test_planilha.py    # testes da leitura
│   └── requirements.txt
└── frontend/
    ├── login.html              # entrar e criar conta
    ├── login.css
    ├── pagina-principal.html   # laboratório de dados
    ├── pagina-principal.css
    ├── tsconfig.json
    └── src/
        ├── auth.ts             # token + cabeçalho Bearer (compartilhado)
        ├── login.ts
        └── pagina-principal.ts # tudo compila para frontend/dist/
```

## Como rodar

```bash
# 1) front-end
npm install
npm run build          # ou: npm run watch

# 2) back-end
cd backend
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python criar_banco.py                               # só na primeira vez; precisa do MySQL ligado
uvicorn main:app --reload
```

Abra http://127.0.0.1:8000 (abre na tela de login).

Para rodar os testes: `pip install pytest httpx` e, dentro de `backend/`, `pytest`.

## Formatos de número aceitos

- `1.234,56`, `R$ 1.234,56`, `-10,5`, `(10,50)` e `12,5%` (vira 12,5), além do formato americano `1,234.56`. O formato é decidido coluna por coluna.
- CSV com `;`, `,`, tabulação ou `|`, em UTF-8 ou no Windows-1252 do Excel.
- Colunas com zero à esquerda (CEP, CPF, códigos) continuam como texto.
- `1.234` sozinho é ambíguo: vale 1234, exceto em CSV separado por vírgula, onde vale 1,234. Nesse caso o site mostra um aviso para conferir.
- Uma coluna com algum texto no meio dos números fica como texto, e o site avisa qual valor atrapalhou.

## Contas (login e senha)

Qualquer pessoa pode criar uma conta na tela de login. As contas ficam no banco MySQL `teixabea`:

- `usuarios`: login e hash da senha (scrypt). A senha em si nunca é guardada.
- `sessoes`: hash do token de cada acesso. Cada login gera um token novo, que vale 7 dias ou até a pessoa sair.

`python criar_banco.py` pede a senha do root do MySQL, cria o banco e um usuário só para o site, e grava a senha dele em `backend/.env` (fora do git).

Cada conta só enxerga os próprios conjuntos.

## Token de administrador

Todas as rotas `/api/*`, menos cadastro e login, exigem `Authorization: Bearer <token>`.

- Na **primeira execução** o servidor cria `backend/tokens.json` com um token de administrador e o mostra no terminal. Na tela de login, clique em "Entrar com token de administrador" e cole.
- Para dar acesso a outra pessoa, edite `backend/tokens.json` e acrescente uma entrada:
  ```json
  { "token": "um-texto-longo-e-aleatorio", "name": "Beatriz", "role": "user" }
  ```
  Gere um token forte com `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
- `role: "user"` só enxerga os próprios conjuntos; `role: "admin"` enxerga todos.
- Não compartilhe nem publique o `tokens.json` (já está no `.gitignore`). Em produção, use HTTPS.

## API

| Método | Rota | O que faz |
|---|---|---|
| POST | `/api/auth/register` | Cria a conta e devolve um token: `{login, password}` |
| POST | `/api/auth/login` | Entra e devolve um token novo: `{login, password}` |
| POST | `/api/auth/logout` | Invalida o token do acesso atual |
| GET | `/api/auth/me` | Valida o token e devolve o usuário |
| GET | `/api/datasets` | Lista os conjuntos salvos |
| POST | `/api/datasets` | Importa `.xlsx`, `.xls` ou `.csv` |
| GET | `/api/datasets/{id}/rows` | Linhas do conjunto (máx. 1000) |
| POST | `/api/datasets/{id}/chart` | Agrega: `{category, value, aggregation}` |
| DELETE | `/api/datasets/{id}` | Exclui o conjunto |

Os dados ficam em `backend/storage/` (um CSV + um JSON por conjunto).
