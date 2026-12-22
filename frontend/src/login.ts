import {
  AuthError,
  clearToken,
  fetchCurrentUser,
  getToken,
  saveToken,
} from "./auth.js";

type Mode = "login" | "register" | "token";

const TEXT: Record<
  Mode,
  { title: string; lead: string; secret: string; submit: string; other: string }
> = {
  login: {
    title: "Entrar",
    lead: "Entre para abrir seu laboratório de dados.",
    secret: "Senha",
    submit: "Entrar",
    other: "Não tem conta? Criar conta",
  },
  register: {
    title: "Criar conta",
    lead: "Escolha um login e uma senha de pelo menos 8 caracteres.",
    secret: "Senha",
    submit: "Criar conta",
    other: "Já tem conta? Entrar",
  },
  token: {
    title: "Entrar com token",
    lead: "Cole o token de administrador.",
    secret: "Token de acesso",
    submit: "Entrar",
    other: "Voltar para login e senha",
  },
};

function $<T extends HTMLElement>(id: string): T {
  const el = document.getElementById(id);
  if (!el) throw new Error(`Elemento #${id} não encontrado`);
  return el as T;
}

const form = $<HTMLFormElement>("login-form");
const loginInput = $<HTMLInputElement>("login-input");
const secretInput = $<HTMLInputElement>("secret-input");
const confirmInput = $<HTMLInputElement>("confirm-input");
const submit = $<HTMLButtonElement>("submit-btn");
const toggle = $<HTMLButtonElement>("toggle-btn");
const errorBox = $("login-error");

let mode: Mode = "login";

const goToApp = (): void => window.location.replace("pagina-principal.html");

function showSecrets(show: boolean): void {
  secretInput.type = confirmInput.type = show ? "text" : "password";
  toggle.textContent = show ? "Ocultar" : "Mostrar";
  toggle.setAttribute("aria-pressed", String(show));
}

function setMode(next: Mode): void {
  mode = next;
  const text = TEXT[mode];
  $("login-title").textContent = text.title;
  $("login-lead").textContent = text.lead;
  $("secret-label").textContent = text.secret;
  $("switch-btn").textContent = text.other;
  submit.textContent = text.submit;
  $("login-group").hidden = mode === "token";
  $("confirm-group").hidden = mode !== "register";
  $("token-hint").hidden = mode === "token";
  secretInput.autocomplete =
    mode === "register"
      ? "new-password"
      : mode === "login"
        ? "current-password"
        : "off";
  secretInput.value = confirmInput.value = "";
  showSecrets(false);
  errorBox.hidden = true;
}

function showError(message: string, field: HTMLInputElement): void {
  errorBox.textContent = message;
  errorBox.hidden = false;
  field.focus();
}

async function requestToken(login: string, password: string): Promise<string> {
  const res = await fetch(`/api/auth/${mode}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ login, password }),
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok)
    throw new AuthError(
      typeof body.detail === "string"
        ? body.detail
        : "Algo deu errado. Tente novamente.",
    );
  return body.token as string;
}

setMode("login");

if (getToken()) {
  fetchCurrentUser()
    .then(goToApp)
    .catch(() => clearToken());
}

toggle.addEventListener("click", () =>
  showSecrets(secretInput.type === "password"),
);
$("switch-btn").addEventListener("click", () => {
  setMode(mode === "login" ? "register" : "login");
  loginInput.focus();
});
$("token-btn").addEventListener("click", () => {
  setMode("token");
  secretInput.focus();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.hidden = true;
  const login = loginInput.value.trim();
  const secret = secretInput.value;

  if (mode !== "token" && !login)
    return showError("Digite o seu login.", loginInput);
  if (!secret.trim())
    return showError(
      mode === "token" ? "Cole o seu token de acesso." : "Digite a sua senha.",
      secretInput,
    );
  if (mode === "register" && secret.length < 8)
    return showError("A senha precisa ter pelo menos 8 caracteres.", secretInput);
  if (mode === "register" && secret !== confirmInput.value)
    return showError("As duas senhas não são iguais.", confirmInput);

  submit.disabled = true;
  submit.textContent = "Aguarde…";
  try {
    if (mode === "token") {
      saveToken(secret.trim());
      await fetchCurrentUser().catch((e: unknown) => {
        clearToken();
        throw e instanceof AuthError
          ? new AuthError(
              "Token inválido. Confira se copiou o token completo.",
            )
          : e;
      });
    } else {
      saveToken(await requestToken(login, secret));
    }
    goToApp();
  } catch (e) {
    showError(
      e instanceof AuthError
        ? e.message
        : "Não foi possível conectar ao servidor. Tente novamente.",
      secretInput,
    );
    submit.disabled = false;
    submit.textContent = TEXT[mode].submit;
  }
});
