import {
  AuthError,
  clearToken,
  fetchCurrentUser,
  getToken,
  saveToken,
} from "./auth.js";

const form = document.getElementById("login-form") as HTMLFormElement;
const input = document.getElementById("token-input") as HTMLInputElement;
const submit = document.getElementById("submit-btn") as HTMLButtonElement;
const toggle = document.getElementById("toggle-btn") as HTMLButtonElement;
const errorBox = document.getElementById("login-error") as HTMLParagraphElement;

const goToApp = (): void => window.location.replace("pagina-principal.html");

function showError(message: string): void {
  errorBox.textContent = message;
  errorBox.hidden = false;
  input.setAttribute("aria-invalid", "true");
}

if (getToken()) {
  fetchCurrentUser()
    .then(goToApp)
    .catch(() => clearToken());
}

toggle.addEventListener("click", () => {
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  toggle.textContent = show ? "Ocultar" : "Mostrar";
  toggle.setAttribute("aria-pressed", String(show));
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const token = input.value.trim();
  errorBox.hidden = true;
  input.removeAttribute("aria-invalid");
  if (!token) return showError("Cole o seu token de acesso.");

  submit.disabled = true;
  submit.textContent = "Verificando…";
  try {
    saveToken(token);
    await fetchCurrentUser();
    goToApp();
  } catch (e) {
    clearToken();
    showError(
      e instanceof AuthError
        ? "Token inválido. Confira se copiou o token completo."
        : "Não foi possível conectar ao servidor. Tente novamente.",
    );
    submit.disabled = false;
    submit.textContent = "Entrar";
    input.focus();
  }
});
