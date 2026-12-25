import { Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle } from "@publikit/ui";
import { Check, X } from "lucide-react";
import { useState, type ReactNode } from "react";

import type { Field, Finding, Language, Terms, Text, Thinking } from "./api";
import { FormError } from "./auth-form";
import { compare, segments, type Letter } from "./findings";
import { named } from "./reasons";

export type Outcome = { model: string; thinking?: Thinking } & (
  | { state: "waiting" | "running" }
  | { state: "refused"; message: string }
  | { state: "failed"; code?: string; message: string }
  | { state: "done"; version: string; findings: Finding[]; terms?: Terms; duration_ms: number }
);

export type Run = { id: number; text: Text; version: string; outcomes: Outcome[] };

export type Verdict = "correct" | "false";
type Marks = Record<string, Verdict | undefined>;

export const LETTERS: Letter[] = ["A", "B"];
/** A and B differ by letter and line style as well, never by colour alone. */
const LINE: Record<Letter, string> = {
  A: "decoration-solid bg-primary/15",
  B: "decoration-dotted bg-warning/25",
};
const NOT_MEASURED = "Not measured";
export const seconds = (ms: number) => `${(ms / 1000).toLocaleString("en", { maximumFractionDigits: 1 })} s`;

export function Results({ run }: { run: Run }) {
  const [marks, setMarks] = useState<Marks>({});
  const { text } = run;

  const settled = run.outcomes.every(({ state }) => state !== "waiting" && state !== "running");
  return (
    <section aria-labelledby="result" className="grid min-w-0 gap-6">
      <div className="grid gap-1">
        <h2 id="result" className="text-lg font-semibold">
          Result
        </h2>
        <p role="status" className="text-sm text-muted-foreground">
          {settled ? "The run is finished." : "The run is in progress. The models answer one after the other."}
        </p>
      </div>
      <Summary run={run} marks={marks} />
      <Compared outcomes={run.outcomes} />
      <div className={`grid min-w-0 gap-6 ${run.outcomes.length > 1 ? "lg:grid-cols-2" : ""}`}>
        {run.outcomes.map((outcome, index) => {
          const letter = LETTERS[index]!;
          return (
            <Answer
              key={outcome.model}
              letter={letter}
              outcome={outcome}
              text={text}
              marks={marks}
              onMark={(id, verdict) => setMarks((all) => ({ ...all, [id]: all[id] === verdict ? undefined : verdict }))}
            />
          );
        })}
      </div>
    </section>
  );
}

function Summary({ run, marks }: { run: Run; marks: Marks }) {
  const count = (letter: Letter, findings: Finding[], verdict?: Verdict) =>
    findings.filter((_, index) => marks[`${letter}${index + 1}`] === verdict).length;
  const columns = run.outcomes.map((outcome, index) => {
    const letter = LETTERS[index]!;
    if (outcome.state !== "done") return ROWS.map(() => (outcome.state in PENDING ? "Pending" : NOT_MEASURED));
    return [
      outcome.findings.length,
      count(letter, outcome.findings, "correct"),
      count(letter, outcome.findings, "false"),
      count(letter, outcome.findings),
      seconds(outcome.duration_ms),
    ];
  });
  return (
    <Card>
      <CardHeader>
        <CardTitle>Summary</CardTitle>
        <CardDescription>Your marks are not saved. They disappear when you reload, sign out or run again.</CardDescription>
      </CardHeader>
      <CardContent>
        <table className="w-full table-fixed text-start text-sm tabular-nums">
          <thead>
            <tr className="border-b align-bottom">
              <th scope="col" className="py-2 pe-4 text-start font-medium">
                Model
              </th>
              {run.outcomes.map((outcome, index) => (
                <th key={outcome.model} scope="col" className="wrap-anywhere py-2 pe-4 text-start font-medium">
                  {LETTERS[index]}: {named(outcome)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ROWS.map((name, row) => (
              <tr key={name} className="border-b last:border-0">
                <th scope="row" className="py-2 pe-4 text-start font-medium">
                  {name}
                </th>
                {columns.map((cells, index) => (
                  <td key={index} className="py-2 pe-4">
                    {cells[row]}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

const ROWS = ["Findings", "Correct", "False", "Not marked", "Duration"];
const PENDING: Record<string, string> = { waiting: "Waiting for its turn…", running: "The model is reading the text…" };

function Compared({ outcomes }: { outcomes: Outcome[] }) {
  const [a, b] = outcomes;
  if (!a || !b) return null;
  let content;
  if (a.state === "done" && b.state === "done") {
    const { both, onlyA, onlyB } = compare(a.findings, b.findings);
    const list = (letter: Letter, numbers: number[]) => numbers.map((number) => `${letter}${number}`).join(", ");
    content = (
      <dl className="grid gap-3 sm:grid-cols-3">
        {[
          ["Found by both", both.length, both.map(([left, right]) => `A${left} and B${right}`).join(", ")],
          ["Only A", onlyA.length, list("A", onlyA)],
          ["Only B", onlyB.length, list("B", onlyB)],
        ].map(([name, total, detail]) => (
          <div key={name}>
            <dt className="text-sm text-muted-foreground">{name}</dt>
            <dd className="font-medium">{total ? `${total} (${detail})` : "None"}</dd>
          </div>
        ))}
      </dl>
    );
  } else if (a.state in PENDING || b.state in PENDING) {
    content = <p>The comparison appears when both models have answered.</p>;
  } else {
    content = <p>There is no comparison, because it needs an answer from both models.</p>;
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Comparison</CardTitle>
        <CardDescription>
          Two findings count as the same when they have the same kind and mark overlapping places. Their reasons can differ.
        </CardDescription>
      </CardHeader>
      <CardContent>{content}</CardContent>
    </Card>
  );
}

function Answer({
  letter,
  outcome,
  text,
  marks,
  onMark,
}: {
  letter: Letter;
  outcome: Outcome;
  text: Text;
  marks: Marks;
  onMark: (id: string, verdict: Verdict) => void;
}) {
  return (
    <Card role="region" aria-label={`Result ${letter}: ${named(outcome)}`} className="min-w-0">
      <CardHeader>
        <CardTitle className="wrap-anywhere">
          {letter}: {named(outcome)}
        </CardTitle>
        {outcome.state === "done" && (
          <CardDescription>
            publishing.proofread {outcome.version}, answered in {seconds(outcome.duration_ms)}, including any wait for the
            device
          </CardDescription>
        )}
      </CardHeader>
      <CardContent className="grid gap-4">
        {outcome.state in PENDING && <p>{PENDING[outcome.state]}</p>}
        {outcome.state === "refused" && (
          <FormError>Not allowed. Nothing was sent to this model. {outcome.message}</FormError>
        )}
        {outcome.state === "failed" && (
          <FormError>
            Failed. {outcome.message}
            {outcome.code && ` (${outcome.code})`}
          </FormError>
        )}
        {outcome.state === "done" && (
          <>
            {text.title.trim() && (
              <Marked name="Title" field="title" text={text.title} letter={letter} findings={outcome.findings} />
            )}
            <Marked name="Body" field="body" text={text.body} letter={letter} findings={outcome.findings} />
            {outcome.terms && <p className="text-sm">{checked(outcome.terms)}</p>}
            {outcome.findings.length === 0 ? (
              <p>No findings. This does not prove that the text is free of errors.</p>
            ) : (
              <ol className="grid gap-4">
                {outcome.findings.map((finding, index) => {
                  const id = `${letter}${index + 1}`;
                  return <Item key={id} id={id} finding={finding} verdict={marks[id]} onMark={onMark} />;
                })}
              </ol>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function checked({ glossary, status }: Terms) {
  if (status === "not_configured") return "Terms were not checked, because no glossary is active for Evaluate.";
  const name = `Terms were checked with glossary ${glossary}.`;
  return status === "complete" ? name : `${name} The list is incomplete, because the text has too many of them.`;
}

export function Marked({
  name,
  field,
  text,
  lang = "tr",
  letter,
  findings,
}: {
  name: string;
  field: Field;
  text: string;
  lang?: Language;
  /** Only needed where two results stand next to each other. */
  letter?: Letter;
  findings: Finding[];
}) {
  const parts = segments(text, field, findings);
  return (
    <div className="grid gap-1">
      <h4 className="text-sm text-muted-foreground">{name}</h4>
      <p lang={lang} className="whitespace-pre-wrap wrap-anywhere leading-8">
        {parts
          ? parts.map((part, index) =>
              part.findings.length === 0 ? (
                part.text
              ) : (
                <mark
                  key={index}
                  className={`rounded-sm px-0.5 text-foreground underline decoration-2 underline-offset-4 ${LINE[letter ?? "A"]}`}
                >
                  {part.text}
                  <sup className="ms-0.5 select-none font-semibold no-underline">
                    {part.findings.map((number) => `${letter ?? ""}${number}`).join(" ")}
                  </sup>
                </mark>
              ),
            )
          : text}
      </p>
      {!parts && <FormError>A reported position does not match this text, so nothing is marked here.</FormError>}
    </div>
  );
}

export const words = (value: string) => value.replaceAll("_", " ");

export function Item({
  id,
  finding,
  verdict,
  disabled,
  children,
  onMark,
}: {
  id: string;
  finding: Finding;
  verdict?: Verdict;
  disabled?: boolean;
  /** Notes on this finding, shown above the marks. */
  children?: ReactNode;
  onMark: (id: string, verdict: Verdict) => void;
}) {
  const choices = [
    ["correct", "Correct", Check],
    ["false", "False", X],
  ] as const;
  return (
    <li className="grid gap-2 border-t pt-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline" size="md">
          {id}
        </Badge>
        <span className="text-sm">
          {words(finding.kind)}, {finding.severity}
          {finding.source && `, ${finding.source}`}
        </span>
      </div>
      <p lang="tr" className="wrap-anywhere text-sm font-medium">
        {finding.spans.map((span) => `“${span.text}”`).join(" · ")}
      </p>
      <p lang="tr" className="wrap-anywhere text-sm">
        {finding.reason}
      </p>
      {finding.replacement !== null && (
        <p className="wrap-anywhere text-sm">
          Suggested: <span lang="tr">{finding.replacement || "remove this text"}</span>
        </p>
      )}
      {finding.review_reason && (
        <p className="text-sm">No suggestion, an editor has to decide: {words(finding.review_reason)}.</p>
      )}
      {children}
      <div role="group" aria-label={`Mark finding ${id}`} className="flex flex-wrap gap-2">
        {choices.map(([value, label, Icon]) => (
          <Button
            key={value}
            size="sm"
            variant={verdict === value ? "default" : "outline"}
            aria-pressed={verdict === value}
            disabled={disabled}
            onClick={() => onMark(id, value)}
          >
            <Icon aria-hidden /> {label}
          </Button>
        ))}
      </div>
    </li>
  );
}