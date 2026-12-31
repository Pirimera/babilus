import { Button } from "@publikit/ui";
import { Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

export function Brand() {
  return (
    <span className="brand">
      <svg width="28" height="31" viewBox="0 0 30 32" fill="none" aria-hidden>
        <path d="M2 3 9 0v22l-7 4z" fill="currentColor" />
        <path d="M11 8 21 3l7 4-17 9z" fill="var(--logo-top)" />
        <path d="M11 18 28 9v8l-17 9z" fill="var(--logo-mid)" />
        <path d="m3 28 7 4 18-10v-3l-17 9-2-1-2-1z" fill="currentColor" />
      </svg>
      babilus
    </span>
  );
}

function useTheme() {
  const [dark, setDark] = useState(() => {
    try {
      return localStorage.getItem("console.appearance") !== "light";
    } catch {
      return true;
    }
  });
  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
  }, [dark]);
  return {
    dark,
    toggle: () => {
      setDark(!dark);
      try {
        localStorage.setItem("console.appearance", dark ? "light" : "dark");
      } catch {
        /* Per-tab theme. */
      }
    },
  };
}

export function Appearance() {
  const { dark, toggle } = useTheme();
  const title = dark ? "Use light theme" : "Use dark theme";
  return (
    <Button variant="ghost" size="icon-sm" title={title} aria-label={title} onClick={toggle}>
      {dark ? <Sun /> : <Moon />}
    </Button>
  );
}
