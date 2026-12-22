const TOKEN_KEY = "teixabea.token";

export interface CurrentUser {
  name: string;
  role: "admin" | "user";
}

export const getToken = (): string | null => localStorage.getItem(TOKEN_KEY);
export const saveToken = (token: string): void =>
  localStorage.setItem(TOKEN_KEY, token);
export const clearToken = (): void => localStorage.removeItem(TOKEN_KEY);

export class AuthError extends Error {}

export async function authFetch(
  url: string,
  init: RequestInit = {},
): Promise<Response> {
  const headers = new Headers(init.headers);
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(url, { ...init, headers });
  if (res.status === 401) {
    clearToken();
    throw new AuthError("Sua sessão expirou. Entre novamente com seu token.");
  }
  return res;
}

export async function fetchCurrentUser(): Promise<CurrentUser> {
  const res = await authFetch("/api/auth/me");
  return res.json() as Promise<CurrentUser>;
}

export function logout(): void {
  clearToken();
  window.location.replace("login.html");
}
