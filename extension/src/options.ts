// Settings page: which Topple server to use, and optionally the visitor's own provider key.
import type { Settings } from "./api";
import { followTheme, loadSettings, normaliseApiUrl, originPattern, saveSettings } from "./settings";

const form = document.getElementById("settings") as HTMLFormElement;
const apiUrl = document.getElementById("api-url") as HTMLInputElement;
const provider = document.getElementById("provider") as HTMLSelectElement;
const apiKey = document.getElementById("api-key") as HTMLInputElement;
const theme = document.getElementById("theme") as HTMLSelectElement;
const note = document.getElementById("note")!;
followTheme(document);

void loadSettings().then((s) => {
  apiUrl.value = s.apiUrl;
  provider.value = s.provider;
  apiKey.value = s.apiKey;
  theme.value = s.theme;
});

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = normaliseApiUrl(apiUrl.value);
  if (!url) {
    note.textContent = "Enter a full http:// or https:// address, like http://localhost:8000";
    return;
  }
  // localhost is granted in the manifest; any other server needs the user's OK once.
  const granted = await chrome.permissions.request({ origins: [originPattern(url)] }).catch(() => false);
  if (!granted && !(await chrome.permissions.contains({ origins: [originPattern(url)] }))) {
    note.textContent = "Chrome needs permission to reach that server. Saved nothing.";
    return;
  }
  const s: Settings = { apiUrl: url, provider: provider.value as Settings["provider"], apiKey: apiKey.value.trim(),
    theme: theme.value as Settings["theme"] };
  await saveSettings(s);
  apiUrl.value = url;
  note.textContent = "Settings saved.";
});
