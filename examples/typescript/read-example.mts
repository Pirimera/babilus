// Display synthetic source material only. Never call a provider.
import { readFileSync } from "node:fs";

type Source = { ref: string; text: string };
const id = process.argv[2] ?? "publishing.brief";
if (!/^[a-z][a-z0-9_]*[.][a-z][a-z0-9_]*$/.test(id)) {
  throw new Error("Expected a domain.task identifier");
}
const path = new URL(
  `../../capabilities/${id.replace(".", "/")}/examples/input.json`,
  import.meta.url,
);
const example: { sources: Source[] } = JSON.parse(readFileSync(path, "utf8"));
console.log(JSON.stringify({ sources: example.sources }, null, 2));
