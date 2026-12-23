import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, it } from "vitest";

/**
 * Publikit is a workspace copy today and an npm package later. Only names in
 * a package's `exports` keep working after that change.
 */
const root = process.cwd();
const sources = readdirSync(join(root, "src"), { recursive: true, encoding: "utf8" })
  .filter((name) => /\.(tsx?|css)$/.test(name))
  .map((name) => ({ name, text: readFileSync(join(root, "src", name), "utf8") }));
const manifest = JSON.parse(readFileSync(join(root, "package.json"), "utf8"));
const declared = Object.keys(manifest.dependencies).filter((name) => name.startsWith("@publikit/"));

it("imports Publikit only through declared packages and public entry points", () => {
  const allowed = new Set(
    declared.flatMap((name) => {
      const { exports } = JSON.parse(readFileSync(join(root, "node_modules", name, "package.json"), "utf8"));
      return Object.keys(exports).map((entry) => name + entry.slice(1));
    }),
  );
  const used = sources.flatMap(({ name, text }) =>
    [...text.matchAll(/(?:from|import)\s*\(?\s*["'](@publikit\/[^"']+)["']/g)].map((match) => ({ name, entry: match[1] })),
  );
  expect(used.length).toBeGreaterThan(0);
  expect(used.filter(({ entry }) => !allowed.has(entry))).toEqual([]);
});

it("never reaches into the workspace copy by path", () => {
  const path = ["packages", "publikit"].join("/");
  expect(sources.filter(({ text }) => text.includes(path)).map(({ name }) => name)).toEqual([]);
});
