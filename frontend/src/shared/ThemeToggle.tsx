import { useState } from "react";

export default function ThemeToggle() {
  const [dark, setDark] = useState(() => document.documentElement.dataset.appearance === "dark");
  const label = dark ? "Light mode" : "Dark mode";

  function toggle() {
    const mode = dark ? "light" : "dark";
    document.documentElement.dataset.appearance = mode;
    setDark(!dark);
    try {
      localStorage.setItem("dsAppearance", mode);
      if (location.hostname === "127.0.0.1" || location.hostname === "localhost") {
        document.cookie = "dsAppearance=" + mode + "; Path=/; Max-Age=31536000; SameSite=Strict";
      }
    } catch { /* Keep the current session usable without storage. */ }
  }

  return (
    <button type="button" className="appearance-toggle" aria-label={label} title={label} onClick={toggle}>
      <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor"
        strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {dark ? <>
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.4 1.4m11.2 11.2L19 19M5 19l1.4-1.4M17.6 6.4 19 5" />
        </> : <path d="M20.8 13A9 9 0 0 1 11 3.2 9 9 0 1 0 20.8 13Z" />}
      </svg>
      <span>{label}</span>
    </button>
  );
}
