import {
  Alert,
  AlertDescription,
  AlertTitle,
  Badge,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Checkbox,
  Field,
  FieldDescription,
  FieldError,
  FieldLabel,
  Input,
  RadioGroup,
  RadioGroupItem,
  Textarea,
} from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { Eye, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ApiError, previewProofread, runProofread, VERSIONS, type Preview, type Session, type Text } from "./api";
import { explain, FormError } from "./auth-form";
import { Comparisons } from "./Comparisons";
import { examples } from "./examples";
import { points, type Letter } from "./findings";
import { FAILED, named, reason, settings } from "./reasons";
import { Results, type Outcome, type Run } from "./Results";

const MAX_TITLE = 512;
const MAX_BODY = 16384;
const LETTERS: Letter[] = ["A", "B"];

/** The part of the fragment after `#evaluate/`. It holds a view name and a run ID, never a text. */
const currentView = () => window.location.hash.match(/^#evaluate\/(comparisons)(?:\/([\w-]+))?$/);

const VIEWS = [
  { href: "#evaluate", label: "Single text" },
  { href: "#evaluate/comparisons", label: "Comparisons" },
];

export function Evaluate({ session }: { session: Session }) {
  const [view, setView] = useState(currentView);
  const [, stored, run] = view ?? [];

  useEffect(() => {
    const follow = () => setView(currentView());
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
  }, []);

  return (
    <>
      <div className="grid gap-3">
        <h2 className="text-lg font-semibold">Evaluate</h2>
        <nav aria-label="Evaluate" className="flex flex-wrap gap-4 text-sm">
          {VIEWS.map(({ href, label }, index) => (
            <a
              key={href}
              href={href}
              aria-current={(index === 1) === Boolean(stored) ? "page" : undefined}
              className="rounded-sm underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-ring aria-[current=page]:font-semibold aria-[current=page]:underline"
            >
              {label}
            </a>
          ))}
        </nav>
      </div>
      {/* Stays mounted, because a look at the stored runs must not discard a text or its marks. */}
      <div hidden={Boolean(stored)} className={stored ? undefined : "flex flex-col gap-6"}>
        <SingleText csrf={session.csrf_token} />
      </div>
      {stored && <Comparisons session={session} runId={run} />}
    </>
  );
}

function SingleText({ csrf }: { csrf: string }) {
  const [text, setText] = useState<Text>({ title: "", body: "" });
  const [version, setVersion] = useState(VERSIONS[0]!);
  // Undefined until someone changes the selection. The device's own model is chosen first.
  const [picked, setPicked] = useState<string[]>();
  const [plan, setPlan] = useState<Preview>();
  const [run, setRun] = useState<Run>();
  const [running, setRunning] = useState(false);
  const stop = useRef<AbortController>(undefined);
  const targets = useQuery({
    queryKey: ["evaluate", version],
    queryFn: ({ signal }) => previewProofread(version, signal),
    retry: false,
    refetchOnWindowFocus: false,
  });

  useEffect(() => () => stop.current?.abort(), []);

  const listed = targets.data?.targets ?? [];
  const allowed = listed.filter((target) => target.allowed);
  const chosen = picked ?? allowed.slice(0, 1).map((target) => target.model);
  const long = {
    title: points(text.title).length > MAX_TITLE,
    body: points(text.body).length > MAX_BODY,
  };
  const ready = text.body.trim() !== "" && !long.title && !long.body && chosen.length > 0;

  // A preview describes one text and one choice of models. Any change makes it outdated.
  function edit(next: Text) {
    setText(next);
    setPlan(undefined);
  }

  function choose(model: string, on: boolean) {
    // Keep the listed order, so A and B do not depend on the order of the clicks.
    const next = new Set(on ? [...chosen, model] : chosen.filter((other) => other !== model));
    setPicked(listed.map((target) => target.model).filter((other) => next.has(other)));
    setPlan(undefined);
  }

  async function preview() {
    // After a failed reload the query still holds the old list, which must not pass as a preview.
    const { data, isError } = await targets.refetch();
    setPlan(isError ? undefined : data);
  }

  async function start(current: Preview) {
    const controller = new AbortController();
    stop.current = controller;
    const outcomes = chosen.map((model): Outcome => {
      const target = current.targets.find((item) => item.model === model);
      const thinking = target?.thinking;
      if (target?.allowed) return { model, thinking, state: "waiting" };
      return { model, thinking, state: "refused", message: reason(target?.reason) };
    });
    // Marks belong to the answers of one run, so a repeated run starts without them.
    const next: Run = { id: (run?.id ?? 0) + 1, text, version: current.version, outcomes };
    setRun(next);
    setPlan(undefined);
    setRunning(true);
    // One after the other. Together they would wait for the same device and distort both durations.
    for (const [index, { model, thinking, state }] of outcomes.entries()) {
      if (state !== "waiting") continue;
      const settle = (outcome: Outcome) => {
        outcomes[index] = outcome;
        if (!controller.signal.aborted) setRun({ ...next, outcomes: [...outcomes] });
      };
      settle({ model, thinking, state: "running" });
      try {
        const { result, duration_ms } = await runProofread(
          current.version,
          model,
          text,
          csrf,
          controller.signal,
        );
        const { findings, glossary = null, checks } = result.output;
        const terms = checks?.terminology && { glossary, status: checks.terminology.status };
        settle({ model, thinking, state: "done", version: result.version, findings, terms, duration_ms });
      } catch (error) {
        const code = error instanceof ApiError ? error.code : undefined;
        settle({ model, thinking, state: "failed", code, message: explain(error as Error, FAILED) });
      }
      if (controller.signal.aborted) return;
    }
    setRunning(false);
  }

  return (
    <>
      <p className="text-sm text-muted-foreground">
        See which contradictions <code>publishing.proofread</code> finds in one Turkish text, with one or two local
        models. The text, results and marks are never stored. They are lost when you reload or sign out.
      </p>

      <Card>
        <CardHeader>
          <CardTitle>Text</CardTitle>
          <CardDescription>Write a text or load a synthetic example from the capability package.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div role="group" aria-label="Examples" className="flex flex-wrap gap-2">
            {examples.map((example) => (
              <Button
                key={example.id}
                variant="outline"
                size="sm"
                className="h-auto min-h-9 whitespace-normal py-1.5 text-start"
                disabled={running}
                onClick={() => edit(example.text)}
              >
                {example.id}: {example.label}
              </Button>
            ))}
          </div>
          <Field invalid={long.title}>
            <FieldLabel>Title (optional)</FieldLabel>
            <Input
              lang="tr"
              autoComplete="off"
              value={text.title}
              disabled={running}
              onChange={(event) => edit({ ...text, title: event.target.value })}
            />
            <FieldError match={long.title}>Use at most {MAX_TITLE} characters.</FieldError>
          </Field>
          <Field invalid={long.body}>
            <FieldLabel>Body</FieldLabel>
            <Textarea
              lang="tr"
              autoComplete="off"
              className="min-h-40"
              value={text.body}
              disabled={running}
              onChange={(event) => edit({ ...text, body: event.target.value })}
            />
            <FieldDescription>
              {points(text.body).length} of {MAX_BODY} characters
            </FieldDescription>
            <FieldError match={long.body}>Use at most {MAX_BODY} characters.</FieldError>
          </Field>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Version and models</CardTitle>
          <CardDescription>Choose one or two local models. Both receive the same text.</CardDescription>
        </CardHeader>
        <CardContent className="grid gap-4">
          <div className="grid gap-2">
            <h4 id="version" className="text-sm font-medium">
              Version
            </h4>
            <RadioGroup
              aria-labelledby="version"
              value={version}
              disabled={running}
              onValueChange={(next) => {
                setVersion(String(next));
                setPlan(undefined);
              }}
            >
              {VERSIONS.map((value) => (
                <Field key={value} className="grid-cols-[auto_1fr] items-center gap-x-3">
                  <RadioGroupItem value={value} className="border-muted-foreground" />
                  <FieldLabel>
                    {value}
                    {value === "0.2.0" && " with terminology"}
                  </FieldLabel>
                </Field>
              ))}
            </RadioGroup>
          </div>
          {targets.isPending && <p role="status">Loading the local models…</p>}
          {targets.isError && <FormError>The models could not be loaded. {explain(targets.error)}</FormError>}
          {targets.isLoadingError && (
            <Button variant="outline" className="justify-self-start" onClick={() => void targets.refetch()}>
              Try again
            </Button>
          )}
          {targets.isSuccess && listed.length === 0 && (
            <p>This device has no local text model, so there is nothing to run here.</p>
          )}
          {listed.map((target) => {
            const on = chosen.includes(target.model);
            return (
              <Field key={target.model} className="grid-cols-[auto_1fr] items-start gap-x-3 gap-y-1">
                <Checkbox
                  checked={on}
                  disabled={running || (!on && chosen.length === 2)}
                  onCheckedChange={(checked) => choose(target.model, checked === true)}
                />
                <FieldLabel className="wrap-anywhere">{named(target)}</FieldLabel>
                <FieldDescription className="col-start-2">
                  {target.default && "The device's own model. "}
                  {settings(target.thinking)}
                  {target.allowed ? "Allowed." : `Not allowed. ${reason(target.reason)}`}
                </FieldDescription>
              </Field>
            );
          })}
          {targets.isSuccess && allowed.length === 1 && (
            <p className="text-sm">
              There is no second model to compare with, because the operator has approved only one local model for this
              capability. You can still run it and mark its findings.
            </p>
          )}
          <div className="flex flex-wrap items-center gap-3">
            <Button variant="outline" disabled={!ready || running || targets.isFetching} onClick={() => void preview()}>
              <Eye aria-hidden /> Preview
            </Button>
            <p className="text-sm text-muted-foreground">A preview calls no model.</p>
          </div>
          {plan && <Plan plan={plan} chosen={chosen} onRun={() => void start(plan)} />}
        </CardContent>
      </Card>

      {run && <Results key={run.id} run={run} />}
    </>
  );
}

function Plan({ plan, chosen, onRun }: { plan: Preview; chosen: string[]; onRun: () => void }) {
  const rows = chosen.map((model) => plan.targets.find((target) => target.model === model) ?? { model, allowed: false, reason: "", thinking: null });
  const count = rows.filter((row) => row.allowed).length;
  return (
    <Alert role="status">
      <AlertTitle>
        Preview of {plan.capability_id} {plan.version}
      </AlertTitle>
      <AlertDescription className="grid gap-3">
        <ul className="grid gap-1">
          {rows.map((row, index) => (
            <li key={row.model} className="wrap-anywhere">
              <Badge variant="outline" size="md">
                {LETTERS[index]}
              </Badge>{" "}
              {named(row)}: {row.allowed ? "allowed, receives the text once" : `not allowed, receives nothing. ${reason(row.reason)}`}
            </li>
          ))}
        </ul>
        <p>
          Nothing leaves this site. Fallback to another model and saved answers are off. No model has been called yet.
        </p>
        {plan.limitations.length > 0 && (
          <ul className="list-disc ps-5" lang="tr">
            {plan.limitations.map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
        )}
        <div>
          <Button disabled={count === 0} onClick={onRun}>
            <Play aria-hidden /> Run {count === 2 ? "both models" : "one model"}
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  );
}