// The owner's library token. Kept apart from the provider settings on purpose: those are sent with every
// upload, this goes only to the library endpoints, so it can never leak to another request.

const KEY = "topple.admin";

function area(local: boolean): Storage | null {
  if (typeof window === "undefined") return null;
  try {
    return local ? window.localStorage : window.sessionStorage;
  } catch {
    return null;
  }
}

/** The saved token, or "" (also on a server render or in a private window). */
export function loadAdminToken(): string {
  try {
    return area(true)?.getItem(KEY) || area(false)?.getItem(KEY) || "";
  } catch {
    return "";
  }
}

export function saveAdminToken(token: string, remember: boolean): void {
  clearAdminToken();
  const t = token.trim();
  if (t) area(remember)?.setItem(KEY, t);
}

export function clearAdminToken(): void {
  area(true)?.removeItem(KEY);
  area(false)?.removeItem(KEY);
}

/** Whether the token is kept across visits (localStorage) rather than until the tab closes. */
export function adminTokenRemembered(): boolean {
  return !!area(true)?.getItem(KEY);
}

export const ADMIN_HEADER = "X-Topple-Admin";
