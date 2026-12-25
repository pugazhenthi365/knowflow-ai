// Remembers the last opened workspace in this browser (a convenience only: the server decides
// access on every request). Storage can be unavailable, so every access is guarded.
const KEY = "knowflow.lastWorkspaceId";

export function getLastWorkspace(): string | null {
  try {
    return window.localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function setLastWorkspace(id: string | null): void {
  try {
    if (id) window.localStorage.setItem(KEY, id);
    else window.localStorage.removeItem(KEY);
  } catch {
    // ignore: private mode or storage disabled
  }
}
