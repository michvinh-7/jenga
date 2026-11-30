// Kept free of React so the server layout can import it.
export const THEME_STORAGE_KEY = "topple-theme";

/** Runs before first paint (inlined in layout.tsx). Dark unless the user chose light. */
export const THEME_INIT_SCRIPT = `try{var t=localStorage.getItem("${THEME_STORAGE_KEY}");document.documentElement.setAttribute("data-theme",t==="light"?"light":"dark")}catch(e){document.documentElement.setAttribute("data-theme","dark")}`;
