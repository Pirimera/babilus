import {
  Badge, Button, Card, CardContent, CardDescription, CardHeader, CardTitle,
  Field, FieldDescription, FieldError, FieldLabel, RadioGroup, RadioGroupItem, Textarea,
} from "@publikit/ui";
import { useQuery } from "@tanstack/react-query";
import { ArrowDown, Play, Plus, Square } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ApiError, BRIEF, PROOFREAD, type Evaluation } from "./api";
import { explain, FormError } from "./auth-form";
import { points } from "./findings";
import { FAILED, named, settings } from "./reasons";
import { Item, Marked, seconds, type Verdict } from "./Results";
import {
  CHECK_VERSION, DRAFT_VERSION, MAX_SOURCES, SOURCE_LIMIT,
  checkDraft, draftBrief, workflowTargets, type Draft,
} from "./workflow";

const EXAMPLE = ["Atölye 8 Mayıs'ta açılacak.", "Önceki duyurudaki tarih değişti. Atölye 10 Mayıs'ta açılacak."];
const errors = {
  ...FAILED,
  INVALID_REQUEST: "The gateway refused the input for this step.",
  INVALID_HANDOFF: "The response did not match this step. The workflow stopped.",
  TARGET_NOT_ALLOWED: "The selected model is no longer approved for this step. Refresh the model list.",
};

type Stage = "Brief" | "Proofreading";

export function Studio({ csrf }: { csrf: string }) {
  const [texts, setTexts] = useState([""]);
  const [picked, setPicked] = useState<string>();
  const [stage, setStage] = useState<Stage>();
  const [draft, setDraft] = useState<Draft>();
  const [answer, setAnswer] = useState<Evaluation>();
  const [failure, setFailure] = useState<string>();
  const controller = useRef<AbortController>(undefined);
  const inputs = useRef(new Map<string, HTMLTextAreaElement>());
  useEffect(() => () => controller.current?.abort(), []);
  const models = useQuery({
    queryKey: ["studio", DRAFT_VERSION, CHECK_VERSION],
    queryFn: ({ signal }) => workflowTargets(signal),
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const targets = models.isSuccess ? models.data : [];
  const target = picked === undefined ? targets[0] : targets.find((item) => item.model === picked);
  const running = Boolean(stage);
  const sources = texts.map((text, index) => ({ text, ref: `source-${index + 1}@1` }));
  const valid = texts.every((text) => text.trim() && points(text).length <= SOURCE_LIMIT);

  function reset(next: string[]) {
    setTexts(next);
    setDraft(undefined);
    setAnswer(undefined);
    setFailure(undefined);
  }

  async function start() {
    if (controller.current || !target || !valid || models.isFetching) return;
    reset(texts);
    const active = new AbortController();
    controller.current = active;
    const { signal } = active;
    let step: Stage = "Brief";
    setStage(step);
    try {
      const next = await draftBrief(sources, target, csrf, signal);
      if (signal.aborted) return;
      setDraft(next);
      if (next.stop) return;
      step = "Proofreading";
      setStage(step);
      const result = await checkDraft(next, target, csrf, signal);
      if (!signal.aborted) setAnswer(result);
    } catch (error) {
      if (signal.aborted) return;
      const message = error instanceof ApiError && (error.status === 401 || error.status === 403) &&
        error.code !== "TARGET_NOT_ALLOWED" ? "Your session does not allow this step." : explain(error as Error, errors);
      setFailure(`${step} stopped. ${message}`);
    } finally {
      if (controller.current === active) {
        controller.current = undefined;
        if (!signal.aborted) setStage(undefined);
      }
    }
  }

  function stop() {
    controller.current?.abort();
    controller.current = undefined;
    setStage(undefined);
    setFailure("Stopped in this tab. A request already sent may still count toward usage.");
  }

  return (
    <section aria-labelledby="studio-title" className="grid gap-5">
      <header className="grid gap-1">
        <div className="flex flex-wrap items-center gap-3">
          <h2 id="studio-title" className="text-xl font-semibold">Studio</h2>
          <Badge variant="outline">Platform playground</Badge>
        </div>
        <p className="text-sm text-muted-foreground">
          Draft a brief from Turkish sources, then check the claims for contradictions. Leaving Studio clears this run.
        </p>
      </header>
      <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle>Sources</CardTitle>
            <CardDescription>Use approved text. Source references apply only to this run.</CardDescription>
          </CardHeader>
          <CardContent className="grid gap-4">
            <div className="flex flex-wrap gap-2">
              <Button size="sm" variant="outline" disabled={running || texts.some(Boolean)} onClick={() => reset(EXAMPLE)}>
                Load example
              </Button>
              <Button size="sm" variant="ghost" disabled={running} onClick={() => reset([""])}>Clear</Button>
            </div>
            {sources.map(({ ref, text }, index) => {
              const size = points(text).length;
              return (
                <Field key={ref} invalid={size > SOURCE_LIMIT}>
                  <FieldLabel>{ref}</FieldLabel>
                  <Textarea
                    ref={(node) => {
                      if (node) inputs.current.set(ref, node);
                      else inputs.current.delete(ref);
                    }}
                    lang="tr"
                    autoComplete="off"
                    className="min-h-28"
                    value={text}
                    disabled={running}
                    onChange={(event) => reset(texts.map((value, i) => i === index ? event.target.value : value))}
                  />
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <FieldDescription>{size} of {SOURCE_LIMIT} characters</FieldDescription>
                    {texts.length > 1 && (
                      <Button size="sm" variant="ghost" disabled={running} aria-label={`Remove ${ref}`}
                        onClick={() => reset(texts.filter((_, i) => i !== index))}>Remove</Button>
                    )}
                  </div>
                  <FieldError match={size > SOURCE_LIMIT}>Shorten this source to {SOURCE_LIMIT} characters.</FieldError>
                </Field>
              );
            })}
            <Button variant="outline" className="justify-self-start" disabled={running || texts.length >= MAX_SOURCES}
              onClick={() => reset([...texts, ""])}><Plus aria-hidden /> Add source</Button>
            <div className="grid gap-3 border-t pt-4">
              <h3 id="studio-model" className="text-sm font-semibold">Local model for both steps</h3>
              {models.isFetching && <p role="status">Checking access…</p>}
              {models.isError && <FormError>Cannot load the models. {explain(models.error)}</FormError>}
              {models.isSuccess && !target && (
                <p role="status">{targets.length ? "Select an available model." : "No local model is approved for both steps."}</p>
              )}
              {targets.length > 0 && (
                <RadioGroup aria-labelledby="studio-model" value={target?.model ?? ""} disabled={running}
                  onValueChange={(name) => { reset(texts); setPicked(String(name)); }}>
                  {targets.map((item) => (
                    <Field key={item.model} className="grid-cols-[auto_1fr] items-center gap-x-3">
                      <RadioGroupItem value={item.model} className="border-muted-foreground" />
                      <FieldLabel className="wrap-anywhere">{named(item)}</FieldLabel>
                      {item.thinking && <FieldDescription className="col-start-2">{settings(item.thinking)}</FieldDescription>}
                    </Field>
                  ))}
                </RadioGroup>
              )}
              <p className="text-sm text-muted-foreground">Each successful step counts as one request. No automatic retries.</p>
              <div className="flex flex-wrap gap-2">
                {running ? (
                  <Button variant="outline" onClick={stop}><Square aria-hidden /> Stop workflow</Button>
                ) : (
                  <Button disabled={!target || !valid || models.isFetching} onClick={() => void start()}>
                    <Play aria-hidden /> Run workflow
                  </Button>
                )}
                <Button variant="ghost" disabled={running || models.isFetching}
                  onClick={() => { reset(texts); void models.refetch(); }}>Refresh models</Button>
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="grid min-w-0 gap-3">
          <Card>
            <CardHeader>
              <CardTitle>1 · Draft a brief</CardTitle>
              <CardDescription>{BRIEF} {DRAFT_VERSION} {draft && `· ${seconds(draft.duration)}`}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3">
              {!draft && <p role="status">{stage === "Brief" ? "Reading the sources…" : "Each claim will link back to its sources."}</p>}
              {draft && <Claims draft={draft} disabled={running} showSource={(ref) => inputs.current.get(ref)?.focus()} />}
            </CardContent>
          </Card>
          <ArrowDown aria-hidden className="mx-auto size-5 text-muted-foreground" />
          <Card>
            <CardHeader>
              <CardTitle>2 · Proofread the draft</CardTitle>
              <CardDescription>{PROOFREAD} {CHECK_VERSION} {answer && `· ${seconds(answer.duration_ms)}`}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-3">
              {answer && draft ? (
                <Review draft={draft} answer={answer} />
              ) : (
                <p role="status">{stage === "Proofreading" ? "Checking the draft…" :
                  failure || draft?.stop ? "No proofreading report." : "Waiting for a draft with evidence for every claim."}</p>
              )}
            </CardContent>
          </Card>
          {failure && <FormError>{failure}</FormError>}
          <p className="text-sm text-muted-foreground">Human review is required. Studio never publishes or changes your sources.</p>
        </div>
      </div>
    </section>
  );
}

function Claims({ draft, disabled, showSource }: { draft: Draft; disabled: boolean; showSource: (ref: string) => void }) {
  return (
    <>
      <ol className="grid gap-3">
        {draft.brief.items.map(({ claim, evidence }, index) => (
          <li key={index} className="grid gap-1">
            <p lang="tr" className="whitespace-pre-wrap wrap-anywhere">{claim}</p>
            <div className="flex flex-wrap gap-1">
              {evidence.map((ref) => (
                <Button key={ref} size="sm" variant="outline" disabled={disabled} aria-label={`Show ${ref}`}
                  onClick={() => showSource(ref)}>{ref}</Button>
              ))}
            </div>
          </li>
        ))}
      </ol>
      {draft.stop && <p role="status">{draft.stop}</p>}
      {draft.brief.missing.length > 0 && (
        <ul lang="tr" className="list-disc ps-5 wrap-anywhere">
          {draft.brief.missing.map((item, index) => <li key={index}>{item}</li>)}
        </ul>
      )}
    </>
  );
}

function Review({ draft, answer }: { draft: Draft; answer: Evaluation }) {
  const [marks, setMarks] = useState<Record<string, Verdict | undefined>>({});
  const { status, findings, checks, glossary } = answer.result.output;
  const terminology = checks?.terminology?.status;
  return (
    <>
      <p role="status">{status === "partial" ? "Partial report. Some checks are incomplete." : "Consistency check complete."}</p>
      <Marked name="Checked draft" field="body" text={draft.body} findings={findings} />
      <p className="text-sm text-muted-foreground">
        {terminology === "not_configured" ? "No active playground glossary. Terms were not checked." : `Glossary ${glossary}.`}
        {terminology === "limit_reached" && " The list of terminology findings is incomplete."}
      </p>
      {findings.length === 0 ? <p>No findings in the completed checks. Verify the draft against the sources.</p> : (
        <>
          <p className="text-sm">Your marks stay in this view until you change the inputs, refresh the models or run again.</p>
          <ol className="grid gap-4">
            {findings.map((finding, index) => {
              const id = String(index + 1);
              return <Item key={id} id={id} finding={finding} verdict={marks[id]}
                onMark={(key, verdict) => setMarks((all) => ({ ...all, [key]: all[key] === verdict ? undefined : verdict }))} />;
            })}
          </ol>
        </>
      )}
    </>
  );
}
