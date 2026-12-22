/**
 * Light/dark theme switch backed by HeroUI's `useTheme` (persists to
 * localStorage and follows the OS preference until the user chooses).
 */
import { Moon, Sun } from "@gravity-ui/icons";
import { Button, Tooltip, useTheme } from "@heroui/react";

export function ThemeToggle() {
  const { resolvedTheme, setTheme } = useTheme("system");
  const isDark = resolvedTheme === "dark";
  return (
    <Tooltip delay={300}>
      <Button
        isIconOnly
        size="sm"
        variant="ghost"
        aria-label={isDark ? "Switch to light theme" : "Switch to dark theme"}
        onPress={() => setTheme(isDark ? "light" : "dark")}
      >
        {isDark ? <Sun className="size-4" /> : <Moon className="size-4" />}
      </Button>
      <Tooltip.Content>{isDark ? "Light mode" : "Dark mode"}</Tooltip.Content>
    </Tooltip>
  );
}
