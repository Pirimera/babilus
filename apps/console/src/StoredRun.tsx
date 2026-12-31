import {
  Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle,
  Field, FieldLabel, Progress, RadioGroup, RadioGroupItem,
} from "@publikit/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Ban, RotateCcw, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import {
  ApiError,
  cancelEvaluation,
  deleteEvaluation,
  getCase,
  getReport,
  markFinding,
  type AutoMark,
  type Case,
  type CaseReport,
  type EvaluationRun,
  type Report,
  type Session,
  type Trial,
} from "./api";
import { explain, FormError } from "./auth-form";
import { measures, type Measure } from "./measures";
import { FAILED, named, settings } from "./reasons";
import { Item, Marked, seconds, type Verdict } from "./Results";
import { person, startError, STATES, useStart, when } from "./runs";

const WAITING: Record<string, string> = {
  normal_work: "Waiting, because normal work goes first.",
  device_busy: "Waiting, because the device is busy.",
  model_paused: "Waiting, because this model is paused after repeated failures in normal work.",
  engine_unavailable: "Waiting, because the model engine does not answer. The call will be repeated.",
  maintenance: "Waiting until maintenance ends.",
  quota: "Waiting, because today's request limit for evaluations is used up. The run continues tomorrow.",
  store_unavailable: "Waiting for the database or the configuration.",
};

const STOPPED: Record<string, string> = {
  calls_blocked: "Some calls were not made, because a model was withdrawn or changed after the start.",
  capability_unavailable: "The gateway no longer has the capability version or set of this run.",
  glossary_unavailable: "The saved glossary version is unavailable. The run stopped without substituting another version.",
  engine_failing: "The model engine did not answer several times in a row.",
};

const CODES: Record<string, string> = {
  ...FAILED,
  ANSWER_NOT_JSON: "The answer was refused, because it is not complete JSON.",
  ANSWER_FORMAT: "The answer was refused, because it does not have the required fields or values.",
  QUOTE_NOT_FOUND: "The answer was refused, because it quotes something that is not in the text.",
  QUOTE_AMBIGUOUS: "The answer was refused, because a quoted expression occurs several times and the place is not certain.",
  PLACE_REPEATED: "The answer was refused, because one finding names the same place twice.",
  REPLACEMENT_REFUSED: "The answer was refused, because it proposes a correction where only a review is allowed.",
  INTERRUPTED: "The gateway stopped three times during this call.",
  TARGET_CHANGED: "The engine model or the thinking settings differ from the start of the run. Nothing was sent.",
};

const AUTO: Record<AutoMark, string> = {
  correct: "Matches an expected error",
  wrong_place: "Touches an expected error, but in the wrong place",
  false: "False warning",
  unscored: "Not scored, because the text is ambiguous",
  terminology: "Glossary match for editorial review",
};

const VERDICTS: Record<Case["verdict"], string> = {
  clean: "clean",
  contradiction: "with an expected error",
  ambiguous: "ambiguous, not scored",
};

type Selection = { title: string; trials: Trial[] };

export function StoredRun({ id, session }: { id: string; session: Session }) {
  const report = useQuery({
    queryKey: ["evaluate", "run", id],
    queryFn: ({ signal }) => getReport(id, signal),
    retry: false,
    refetchInterval: (query) => (query.state.data?.run.state === "running" ? 2_000 : false),
  });
  const back = (
    <a href="#evaluate/comparisons" className="justify-self-start text-sm underline underline-offset-4">
      New run
    </a>
  );
  if (report.isPending) return <p role="status">Loading the report…</p>;
  if (!report.data) {
    const missing = report.error instanceof ApiError && report.error.status === 404;
    return (
      <div className="grid gap-4">
        <FormError>{missing ? "This run does not exist. It may have been deleted." : explain(report.error!)}</FormError>
        {back}
      </div>
    );
  }
  return (
    <section aria-labelledby="run" className="grid min-w-0 gap-6">
      {back}
      {report.isError && <FormError>This report may be out of date. {explain(report.error)}</FormError>}
      <Head run={report.data.run} session={session} />
      <Numbers key={id} report={report.data} session={session} />
    </section>
  );
}

function Head({ run, session }: { run: EvaluationRun; session: Session }) {
  const client = useQueryClient();
  const [asking, setAsking] = useState(false);
  const again = useStart(session);
  const cancel = useMutation({
    mutationFn: () => cancelEvaluation(run.id, session.csrf_token),
    onSuccess: () => client.invalidateQueries({ queryKey: ["evaluate"] }),
  });
  const remove = useMutation({
    mutationFn: () => deleteEvaluation(run.id, session.csrf_token),
    onSuccess: async () => {
      window.location.hash = "#evaluate/comparisons";
      client.removeQueries({ queryKey: ["evaluate", "run", run.id] });
      client.removeQueries({ queryKey: ["evaluate", "case", run.id] });
      await client.invalidateQueries({ queryKey: ["evaluate", "runs"] });
    },
  });
  const running = run.state === "running";
  const error = cancel.error ?? remove.error;
  const facts = [
    ["Set", `${run.set.title}, version ${run.set.version}`],
    ["Capability", `${run.capability_id} ${run.capability_version}`],
    ...(run.glossary ? [["Evaluate glossary", run.glossary]] : []),
    ...run.targets.map((target) => [
      `Model ${target.slot}`,
      `${target.model}, ${target.confirmed_models.length ? `confirmed by the engine as ${target.confirmed_models.join(", ")}` : "not confirmed by the engine yet"}`,
    ]),
    ...run.targets.map((target) => [
      `Thinking ${target.slot}`,
      target.thinking ? `On. ${settings(target.thinking).trim()}` : "Off",
    ]),
    ["Repeats", String(run.repeats)],
    ["Started", `${when(run.created_at)} by ${person(run.created_by)}`],
    ...(run.finished_at ? [["Ended", when(run.finished_at)]] : []),
  ];
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h3 id="run" className="flex flex-wrap items-center gap-3">
            Run of {when(run.created_at)} <Badge variant="outline">{STATES[run.state]}</Badge>
          </h3>
        </CardTitle>
        <CardDescription role="status">
          {run.finished} of {run.planned} calls finished.{" "}
          {running && run.waiting && (WAITING[run.waiting] ?? "Waiting.")}
          {run.state === "incomplete" && (STOPPED[run.stop_reason ?? ""] ?? "The run ended early.")}
          {run.state === "cancelled" && `Cancelled by ${person(run.cancelled_by ?? "")}.`}
          {(run.state === "cancelled" || run.state === "incomplete") && " The numbers below cover the finished part only."}
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {running && <Progress aria-label="Finished calls" value={run.finished} max={run.planned} trackClassName="h-2" />}
        <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-[auto_1fr]">
          {facts.map(([name, value]) => (
            <div key={name} className="contents">
              <dt className="text-muted-foreground">{name}</dt>
              <dd className="wrap-anywhere">{value}</dd>
            </div>
          ))}
        </dl>
        <p className="text-sm text-muted-foreground">
          This report compares models on synthetic texts. It changes neither routing nor any policy.
        </p>
        {error && <FormError>{explain(error)}</FormError>}
        {again.isError && <FormError>{startError(again.error)}</FormError>}
        <div className="flex flex-wrap gap-3">
          {running ? (
            <Button variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate()}>
              <Ban aria-hidden /> Cancel run
            </Button>
          ) : (
            <Button
              variant="outline"
              disabled={again.isPending}
              onClick={() =>
                again.mutate({
                  set_id: run.set.id,
                  set_version: run.set.version,
                  capability_version: run.capability_version,
                  ...(run.glossary && { glossary: run.glossary }),
                  models: run.targets.map((target) => target.model),
                  repeats: run.repeats,
                })
              }
            >
              <RotateCcw aria-hidden /> Run the same plan again
            </Button>
          )}
          {/* The gateway refuses other roles too. */}
          {!running && session.user.role === "admin" && !asking && (
            <Button variant="outline" onClick={() => setAsking(true)}>
              <Trash2 aria-hidden /> Delete run
            </Button>
          )}
        </div>
        {asking && (
          <div role="group" aria-label="Confirm deletion" className="flex flex-wrap items-center gap-3 border-t pt-4">
            <p className="text-sm">Delete this run with its results and marks? This cannot be undone.</p>
            <Button variant="destructive" disabled={remove.isPending} onClick={() => remove.mutate()}>
              Delete permanently
            </Button>
            <Button variant="outline" onClick={() => setAsking(false)}>
              Keep it
            </Button>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

const percent = (value: number, total: number) =>
  (value / total).toLocaleString("en", { style: "percent", maximumFractionDigits: 1 });

function shown({ value, total, unit }: Measure) {
  if (value === null) return "Not measured";
  if (unit === "ms") return seconds(value);
  if (total === undefined || total === 0) return String(value);
  return `${value} of ${total} (${percent(value, total)})`;
}

function ReportFilter({ label, options, value, onChange }: {
  label: string;
  options: { value: string; label: string }[];
  value: string;
  onChange: (value: string) => void;
}) {
  return (
    <div className="grid gap-2">
      <span className="text-sm font-medium">{label}</span>
      <RadioGroup aria-label={label} className="flex flex-wrap gap-x-5 gap-y-2" value={value} onValueChange={onChange}>
        {options.map((option) => (
          <Field key={option.value} className="grid-cols-[auto_1fr] items-center gap-x-2">
            <RadioGroupItem value={option.value} className="border-muted-foreground" />
            <FieldLabel>{option.label}</FieldLabel>
          </Field>
        ))}
      </RadioGroup>
    </div>
  );
}

function Numbers({ report: source, session }: { report: Report; session: Session }) {
  const [filters, setFilters] = useState({ group: "all", repeat: "all" });
  const [chosen, setChosen] = useState<{ slot?: Trial["slot"]; key: string }>();
  const [open, setOpen] = useState<string>();
  function change(key: keyof typeof filters, value: string) {
    setFilters((current) => ({ ...current, [key]: value }));
    setChosen(undefined);
    setOpen(undefined);
  }

  const selectedRepeat = filters.repeat === "all" ? undefined : Number(filters.repeat);
  const filtered = selectedRepeat !== undefined || filters.group !== "all";
  const cases = source.cases.filter((item) => filters.group === "all" || item.group === filters.group);
  const ids = new Set(cases.map((item) => item.id));
  const trials = source.trials.filter(
    (item) => ids.has(item.case_id) && (selectedRepeat === undefined || item.repeat === selectedRepeat),
  );
  const report = { run: source.run, cases, trials };
  const columns = report.run.targets.map((target) => ({ ...target, rows: measures(report, target.slot) }));

  // Looked up again on every render, so the list follows a run in progress.
  let selection: Selection | undefined;
  if (chosen?.key === "all") {
    selection = { title: filtered ? "Matching texts" : "All texts", trials };
  } else if (chosen) {
    const row = columns.find((column) => column.slot === chosen.slot)?.rows.find((item) => item.key === chosen.key);
    if (row) selection = { title: `${chosen.slot}: ${row.label}`, trials: row.trials };
  }

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Report</CardTitle>
          <CardDescription>
            Choose a number to see its texts. A trial is one text in one repeat. Refused and failed answers do not count as
            missed errors.
            {report.run.glossary && " The gateway checks terms locally on accepted answers. Only contradictions have expected results."}
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div className="flex flex-wrap gap-x-10 gap-y-4">
            <ReportFilter
              label="Text length"
              options={[
                { value: "all", label: "All lengths" },
                { value: "short", label: "Short" },
                { value: "long", label: "Long" },
              ]}
              value={filters.group}
              onChange={(value) => change("group", value)}
            />
            {report.run.repeats > 1 && (
              <ReportFilter
                label="Repeat"
                options={[
                  { value: "all", label: "All repeats" },
                  ...Array.from({ length: report.run.repeats }, (_, i) => ({ value: String(i + 1), label: String(i + 1) })),
                ]}
                value={filters.repeat}
                onChange={(value) => change("repeat", value)}
              />
            )}
          </div>
          <p role="status" className="text-sm text-muted-foreground">
            Showing {cases.length} of {source.cases.length} texts and {trials.length} of {source.trials.length} trials.
          </p>
          <table aria-label="Report" className="w-full table-fixed text-start text-sm tabular-nums">
            <thead>
              <tr className="border-b align-bottom">
                <th scope="col" className="py-2 pe-4 text-start font-medium">
                  Model
                </th>
                {columns.map((column) => (
                  <th key={column.slot} scope="col" className="wrap-anywhere py-2 pe-4 text-start font-medium">
                    {column.slot}: {named(column)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {columns[0]!.rows.map(({ key, label }, index) => (
                <tr key={key} className="border-b last:border-0">
                  <th scope="row" className="py-2 pe-4 text-start font-medium">
                    {label}
                  </th>
                  {columns.map(({ slot, rows }) => {
                    const row = rows[index]!;
                    return (
                      <td key={slot} className="py-2 pe-4">
                        {row.trials.length > 0 ? (
                          <button
                            type="button"
                            aria-label={`${slot}, ${label}: ${shown(row)}`}
                            aria-pressed={chosen?.slot === slot && chosen.key === key}
                            className="cursor-pointer rounded-sm text-start underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-ring aria-pressed:font-semibold"
                            onClick={() => {
                              setChosen({ slot, key });
                              setOpen(undefined);
                            }}
                          >
                            {shown(row)}
                          </button>
                        ) : (
                          shown(row)
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <Button
            variant="outline"
            className="justify-self-start"
            onClick={() => {
              setChosen({ key: "all" });
              setOpen(undefined);
            }}
          >
            {filtered ? "Show matching texts" : "Show all texts"}
          </Button>
        </CardContent>
      </Card>
      {selection && <Texts report={report} selection={selection} open={open} onOpen={setOpen} />}
      {open && <Detail key={open} name={open} run={report.run} repeat={selectedRepeat} session={session} />}
    </>
  );
}

function Texts({
  report,
  selection,
  open,
  onOpen,
}: {
  report: Report;
  selection: Selection;
  open?: string;
  onOpen: (name: string) => void;
}) {
  const cases = new Map(report.cases.map((item) => [item.id, item]));
  // One line per text, in the order of the selection. A text can appear in several trials.
  const names = [...new Set(selection.trials.map((trial) => trial.case_id))];
  const repeats = (name: string) => selection.trials.filter((trial) => trial.case_id === name).map((trial) => trial.repeat);
  return (
    <Card role="region" aria-label={selection.title}>
      <CardHeader>
        <CardTitle>{selection.title}</CardTitle>
        <CardDescription>
          {names.length} {names.length === 1 ? "text" : "texts"}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="grid max-h-96 gap-2 overflow-y-auto sm:grid-cols-2 lg:grid-cols-3">
          {names.map((name) => {
            const item = cases.get(name);
            return (
              <li key={name}>
                <Button
                  variant={open === name ? "default" : "outline"}
                  aria-pressed={open === name}
                  size="sm"
                  className="h-auto min-h-9 w-full justify-start whitespace-normal py-1.5 text-start"
                  onClick={() => onOpen(name)}
                >
                  {name}: {item?.words} words, {item && VERDICTS[item.verdict]}
                  {report.run.repeats > 1 && `, repeat ${[...new Set(repeats(name))].join(", ")}`}
                </Button>
              </li>
            );
          })}
        </ul>
      </CardContent>
    </Card>
  );
}

function Detail({ name, run, repeat, session }: { name: string; run: EvaluationRun; repeat?: number; session: Session }) {
  const client = useQueryClient();
  const heading = useRef<HTMLHeadingElement>(null);
  const detail = useQuery({
    queryKey: ["evaluate", "case", run.id, name],
    queryFn: ({ signal }) => getCase(run.id, name, signal),
    retry: false,
    refetchInterval: run.state === "running" ? 5_000 : false,
  });
  const mark = useMutation({
    mutationFn: ({ position, finding, verdict }: { position: number; finding: number; verdict: Verdict | null }) =>
      markFinding(run.id, position, finding, verdict, session.csrf_token),
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["evaluate", "case", run.id, name] }),
        client.invalidateQueries({ queryKey: ["evaluate", "run", run.id] }),
      ]),
  });
  const loaded = detail.isSuccess;
  // The case opens below a long list, so bring people there.
  useEffect(() => {
    if (loaded) heading.current?.focus();
  }, [loaded]);

  if (detail.isPending) return <p role="status">Loading {name}…</p>;
  if (!detail.data) return <FormError>The text could not be loaded. {explain(detail.error!)}</FormError>;
  const { case: item, input, trials } = detail.data;
  return (
    <section aria-labelledby="case" className="grid min-w-0 gap-6">
      <h3 id="case" ref={heading} tabIndex={-1} className="scroll-mt-4 text-lg font-semibold outline-none">
        {name}: {item.words} words, {VERDICTS[item.verdict]}
      </h3>
      <Expected detail={detail.data} />
      {mark.isError && <FormError>The mark was not saved. {explain(mark.error)}</FormError>}
      <div className={`grid min-w-0 gap-6 ${run.targets.length > 1 ? "lg:grid-cols-2" : ""}`}>
        {trials.filter((trial) => repeat === undefined || trial.repeat === repeat)
          .sort((a, b) => a.repeat - b.repeat || a.slot.localeCompare(b.slot))
          .map((trial) => (
            <Answer
              key={trial.position}
              trial={trial}
              input={input}
              model={named(run.targets.find((target) => target.slot === trial.slot)!)}
              repeats={run.repeats}
              busy={mark.isPending}
              onMark={(finding, verdict) => mark.mutate({ position: trial.position, finding, verdict })}
            />
          ))}
      </div>
    </section>
  );
}

function Expected({ detail: { case: item, input, expected, note } }: { detail: CaseReport }) {
  return (
    <Card role="region" aria-label="Text and expected result">
      <CardHeader>
        <CardTitle>Text and expected result</CardTitle>
        <CardDescription>The models received the text without the expected result.</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {input.title && (
          <div className="grid gap-1">
            <h4 className="text-sm text-muted-foreground">Title</h4>
            <p lang="tr" className="wrap-anywhere">
              {input.title}
            </p>
          </div>
        )}
        <div className="grid gap-1">
          <h4 className="text-sm text-muted-foreground">Body</h4>
          <p lang="tr" className="whitespace-pre-wrap wrap-anywhere">
            {input.body}
          </p>
        </div>
        <div className="grid gap-1">
          <h4 className="text-sm text-muted-foreground">Expected result</h4>
          {expected.length === 0 ? (
            <p>No warning. Any warning here is false.</p>
          ) : (
            <ol className="grid list-decimal gap-1 ps-5">
              {expected.map((sides, index) => (
                <li key={index} lang="tr" className="wrap-anywhere">
                  {sides.map((places) => places.map((place) => `“${place.text}”`).join(" / ")).join(" · ")}
                </li>
              ))}
            </ol>
          )}
          {item.verdict === "ambiguous" && <p className="text-sm">People can disagree here, so the text counts in no rate.</p>}
          {note && (
            <p lang="tr" className="text-sm text-muted-foreground">
              {note}
            </p>
          )}
        </div>
      </CardContent>
    </Card>
  );
}

function Answer({
  trial,
  input,
  model,
  repeats,
  busy,
  onMark,
}: {
  trial: Trial;
  input: CaseReport["input"];
  model: string;
  repeats: number;
  busy: boolean;
  onMark: (finding: number, verdict: Verdict | null) => void;
}) {
  const { slot, findings = [] } = trial;
  const title = `${slot}: ${model}${repeats > 1 ? `, repeat ${trial.repeat}` : ""}`;
  const missed = trial.conflicts.flatMap((state, index) => (state === "missed" ? [index + 1] : []));
  return (
    <Card role="region" aria-label={`Result ${title}`} className="min-w-0">
      <CardHeader>
        <CardTitle className="wrap-anywhere">{title}</CardTitle>
        {trial.state === "answered" && trial.duration_ms !== null && (
          <CardDescription>Answered in {seconds(trial.duration_ms)}, including any wait for the device</CardDescription>
        )}
      </CardHeader>
      <CardContent className="grid gap-4">
        {trial.state === "pending" && <p>This call has not been made.</p>}
        {(trial.state === "refused" || trial.state === "failed" || trial.state === "blocked") && (
          <FormError>
            {{ refused: "Refused.", failed: "Failed.", blocked: "Not sent." }[trial.state]}{" "}
            {CODES[trial.code ?? ""] ?? "There is no answer."}
            {trial.code && ` (${trial.code})`}
          </FormError>
        )}
        {trial.state === "answered" && (
          <>
            {input.title && <Marked name="Title" field="title" text={input.title} letter={slot} findings={findings} />}
            <Marked name="Body" field="body" text={input.body} letter={slot} findings={findings} />
            {trial.terminology === "limit_reached" && <p>The glossary check reached its limit. Some matches are missing.</p>}
            {missed.length > 0 && <p className="text-sm font-medium">Missed: expected error {missed.join(", ")}</p>}
            {findings.length === 0 ? (
              <p>No findings.</p>
            ) : (
              <ol className="grid gap-4">
                {findings.map((finding, index) => {
                  const number = index + 1;
                  const review = trial.reviews.find((entry) => entry.finding === number);
                  return (
                    <Item
                      key={number}
                      id={`${slot}${number}`}
                      finding={finding}
                      verdict={review?.verdict}
                      disabled={busy}
                      onMark={(_, verdict) => onMark(number, review?.verdict === verdict ? null : verdict)}
                    >
                      <p className="text-sm">Automatic result: {AUTO[trial.marks[index] ?? "unscored"]}</p>
                      {review && (
                        <p className="text-sm text-muted-foreground">
                          Marked {review.verdict} by {person(review.marked_by)}, {when(review.marked_at)}
                        </p>
                      )}
                    </Item>
                  );
                })}
              </ol>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}
