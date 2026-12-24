import cases from "../../../capabilities/publishing/proofread/eval/cases.jsonl?raw";

import type { Text } from "./api";
import { points } from "./findings";

/** The pack's synthetic inputs. Expected answers stay out, so nothing can send or show them. */
export const examples: { id: string; label: string; text: Text }[] = cases
  .split("\n")
  .filter((line) => line.trim())
  .map((line) => {
    const { case_id, input } = JSON.parse(line) as { case_id: string; input: { title?: string; body: string } };
    const text = { title: input.title ?? "", body: input.body };
    const name = points(text.title || (text.body.split("\n")[0] ?? ""));
    return { id: case_id, label: name.length > 40 ? `${name.slice(0, 40).join("")}…` : name.join(""), text };
  });