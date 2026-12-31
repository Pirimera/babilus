import { Button } from "@publikit/ui";
import { Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

import lightLogo from "../../../brand/1-logotype/babilus-logotype-renkli-kucuk-boy.svg";
import darkLogo from "../../../brand/1-logotype/babilus-logotype-beyaz-kucuk-boy.svg";
import lightIcon from "../../../brand/3-ikon/babilus-ikon-renkli.svg";
import darkIcon from "../../../brand/3-ikon/babilus-ikon-beyaz.svg";

export function Brand() {
  return (
    <span className="brand">
      <img className="wordmark day" src={lightLogo} alt="Babilus" />
      <img className="wordmark night" src={darkLogo} alt="Babilus" />
      <img className="mark day" src={lightIcon} alt="Babilus" />
      <img className="mark night" src={darkIcon} alt="Babilus" />
    </span>
  );
}

export function Loading({ label }: { label: string }) {
  return (
    <main className="loading-page">
      <h1 className="sr-only">Babilus Console</h1>
      <img className="day" src={lightIcon} alt="" width="48" height="51" />
      <img className="night" src={darkIcon} alt="" width="48" height="51" />
      <span role="status">{label}</span>
    </main>
  );
}

export function prefersDark() {
  try {
    return localStorage.getItem("console.appearance") === "dark";
  } catch {
    return false;
  }
}

function useTheme() {
  const [dark, setDark] = useState(prefersDark);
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
