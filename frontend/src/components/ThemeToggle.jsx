import { useState } from "react";
import { MoonIcon, SunIcon } from "./icons";

export default function ThemeToggle() {
  // index.html sets the starting theme before the page is drawn.
  const [theme, setTheme] = useState(document.documentElement.dataset.theme);
  const next = theme === "dark" ? "light" : "dark";
  const Icon = theme === "dark" ? SunIcon : MoonIcon;

  const toggle = () => {
    const root = document.documentElement;
    // Everything changes colour at once instead of each part fading on its own.
    root.classList.add("theme-switching");
    root.dataset.theme = next;
    requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("theme-switching")));
    setTheme(next);
    try {
      localStorage.setItem("wayfarer-theme", next);
    } catch {
      // Storage is blocked. The theme still applies until the page reloads.
    }
  };

  return (
    <button className="icon-btn" onClick={toggle} aria-label={`Switch to ${next} theme`} title={`Switch to ${next} theme`}>
      <Icon width={18} height={18} />
    </button>
  );
}
