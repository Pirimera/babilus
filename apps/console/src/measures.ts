import type { Case, Report, Trial } from "./api";

/** One number of the report with the calls behind it, so a count and its list cannot differ. */
export type Measure = {
  key: string;
  label: string;
  /** Null when there is nothing to measure yet. */
  value: number | null;
  /** What the value is a part of. Without it the value stands alone. */
  total?: number;
  unit?: "ms";
  trials: Trial[];
};

export function median(values: number[]): number | null {
  if (values.length === 0) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = sorted.length / 2;
  return sorted.length % 2 ? sorted[Math.floor(middle)]! : (sorted[middle - 1]! + sorted[middle]!) / 2;
}

const count = <T>(items: T[], wanted: T) => items.filter((item) => item === wanted).length;
const sum = (trials: Trial[], of: (trial: Trial) => number) => trials.reduce((total, trial) => total + of(trial), 0);

/** The rows for one model. Every slot returns the same rows in the same order. */
export function measures({ run, cases, trials }: Report, slot: Trial["slot"]): Measure[] {
  const verdicts = new Map(cases.map((item): [string, Case["verdict"]] => [item.id, item.verdict]));
  const all = trials.filter((trial) => trial.slot === slot);
  const finished = all.filter((trial) => trial.state !== "pending");
  const answered = all.filter((trial) => trial.state === "answered");
  const timed = answered.filter((trial): trial is Trial & { duration_ms: number } => trial.duration_ms !== null);
  const clean = answered.filter((trial) => verdicts.get(trial.case_id) === "clean");
  const scored = answered.filter((trial) => verdicts.get(trial.case_id) !== "ambiguous");

  const texts = (key: string, label: string, from: Trial[], pick: (trial: Trial) => boolean): Measure => {
    const found = from.filter(pick);
    return { key, label, value: from.length ? found.length : null, total: from.length, trials: found };
  };
  /** Counts errors or findings, of which one text can have several. */
  const parts = (key: string, label: string, of: (trial: Trial) => number, total?: number): Measure => ({
    key,
    label,
    value: total === 0 ? null : sum(answered, of),
    total,
    trials: answered.filter((trial) => of(trial) > 0),
  });

  const expected = sum(answered, (trial) => trial.conflicts.length);
  const warnings = sum(scored, (trial) => trial.marks.length - count(trial.marks, "terminology"));
  const reviewed = (verdict: string, term = false) => (trial: Trial) =>
    trial.reviews.filter((mark) => mark.verdict === verdict && (trial.marks[mark.finding - 1] === "terminology") === term).length;
  return [
    { key: "trials", label: "Trials finished", value: finished.length, total: all.length, trials: finished },
    texts("answered", "Accepted answers", finished, (trial) => trial.state === "answered"),
    texts("refused", "Refused answers", finished, (trial) => trial.state === "refused"),
    texts("failed", "Failed calls", finished, (trial) => trial.state === "failed"),
    texts("blocked", "Calls not made", all, (trial) => trial.state === "blocked" || trial.state === "pending"),
    texts("clean", "Clean texts with a false warning", clean, (trial) => trial.marks.includes("false")),
    parts("found", "Expected errors found", (trial) => count(trial.conflicts, "correct"), expected),
    parts("misplaced", "Expected errors marked in the wrong place", (trial) => count(trial.conflicts, "wrong_place"), expected),
    parts("missed", "Expected errors missed", (trial) => count(trial.conflicts, "missed"), expected),
    parts("false", "False warnings among all warnings", (trial) => count(trial.marks, "false"), warnings),
    parts("unscored", "Warnings in ambiguous texts, not scored", (trial) => count(trial.marks, "unscored")),
    parts("person-correct", run.glossary ? "Contradictions marked correct" : "Marked correct by a person", reviewed("correct")),
    parts("person-false", run.glossary ? "Contradictions marked false" : "Marked false by a person", reviewed("false")),
    ...(run.glossary ? [
      parts("terms", "Glossary matches", (trial) => count(trial.marks, "terminology")),
      parts("term-correct", "Glossary matches marked correct", reviewed("correct", true)),
      parts("term-false", "Glossary matches marked false", reviewed("false", true)),
      texts("term-limit", "Trials with omitted matches", answered, (trial) => trial.terminology === "limit_reached"),
    ] : []),
    {
      key: "duration",
      label: "Median duration of accepted answers",
      value: median(timed.map((trial) => trial.duration_ms)),
      unit: "ms",
      // The slowest first, because those are the ones to look at.
      trials: timed.sort((a, b) => b.duration_ms - a.duration_ms),
    },
  ];
}
