import { cleanup } from "@testing-library/react";
import { afterEach, vi } from "vitest";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// jsdom has no animations. The radio button waits for them.
Element.prototype.getAnimations ??= () => [];
