import { Button, Field, FieldDescription, FieldLabel, Input, PasswordInput } from "@publikit/ui";
import { useMutation, useQuery } from "@tanstack/react-query";
import { QRCodeSVG } from "qrcode.react";
import { useState, type FormEvent } from "react";

import { completeSetup, startSetup } from "./api";
import { AuthPage, CodeField, explain, FormError } from "./auth-form";

const TOKEN = /^[A-Za-z0-9_-]{43}$/;

const MESSAGES = {
  INVALID_SETUP_TOKEN: "This setup token was used, replaced or has expired. Ask an administrator for a new one.",
  INVALID_CREDENTIALS: "The code is wrong. Check that your device clock is correct and try the next code.",
  INVALID_REQUEST: "Check the password and code.",
  PASSWORD_REJECTED: "This password is easy to guess. Choose another one that does not contain your username.",
};

type Props = {
  /** Empty when the page was opened without a token. */
  token: string;
  onToken: (token: string) => void;
  onDone: (username: string) => void;
};

export function Setup({ token, onToken, onDone }: Props) {
  return TOKEN.test(token) ? (
    <Enroll key={token} token={token} onDone={onDone} />
  ) : (
    <AskToken rejected={token !== ""} onToken={onToken} />
  );
}

function BackToSignIn() {
  return (
    <a className="text-sm text-muted-foreground underline underline-offset-4" href="#">
      Back to sign-in
    </a>
  );
}

function AskToken({ rejected, onToken }: { rejected: boolean; onToken: (token: string) => void }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onToken(String(new FormData(event.currentTarget).get("token")).trim());
  }

  return (
    <AuthPage title="Set up your account" description="An administrator or the server command gives you a setup token.">
      {rejected && <FormError>This is not a complete setup token. Copy all 43 characters.</FormError>}
      <form className="grid gap-4" onSubmit={submit}>
        <Field>
          <FieldLabel>Setup token</FieldLabel>
          <PasswordInput name="token" autoComplete="off" labels={{ toggle: "Show token" }} required />
        </Field>
        <Button type="submit">Continue</Button>
      </form>
      <BackToSignIn />
    </AuthPage>
  );
}

function Enroll({ token, onDone }: { token: string; onDone: (username: string) => void }) {
  const [code, setCode] = useState("");
  const [mismatch, setMismatch] = useState(false);
  // Asking again returns the same secret. Do not keep it once this page closes.
  const enrollment = useQuery({
    queryKey: ["setup", token],
    queryFn: ({ signal }) => startSetup(token, signal),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });
  const finish = useMutation({
    networkMode: "always",
    gcTime: 0,
    retry: false,
    mutationFn: completeSetup,
    onSuccess: () => onDone(enrollment.data?.username ?? ""),
    onError: () => setCode(""),
  });

  if (enrollment.isPending) {
    return (
      <AuthPage title="Set up your account" description="Two short steps.">
        <p role="status">Checking the setup token…</p>
      </AuthPage>
    );
  }
  if (enrollment.isError) {
    return (
      <AuthPage title="Set up your account" description="The setup cannot continue.">
        <FormError>{explain(enrollment.error, MESSAGES)}</FormError>
        <Button variant="outline" disabled={enrollment.isFetching} onClick={() => void enrollment.refetch()}>
          Try again
        </Button>
        <BackToSignIn />
      </AuthPage>
    );
  }

  const { username, totp_secret, otpauth_uri } = enrollment.data;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const password = String(form.get("new-password"));
    const differs = password !== form.get("confirm-password");
    setMismatch(differs);
    if (differs) finish.reset();
    else finish.mutate({ setup_token: token, password, code });
  }

  return (
    <AuthPage title={`Set up ${username}`} description="Connect an authenticator app, then choose a password.">
      <section aria-labelledby="authenticator" className="grid gap-3">
        <h2 id="authenticator" className="text-sm font-semibold">
          1. Scan this code with your authenticator app
        </h2>
        {/* Drawn in the browser. The secret never goes to another service. */}
        <QRCodeSVG value={otpauth_uri} size={192} marginSize={4} title="Authenticator QR code" className="mx-auto rounded-md" />
        <p className="text-sm text-muted-foreground">
          No camera? Enter this key in the app.
          <code className="mt-1 block font-mono text-foreground break-all select-all">
            {totp_secret.match(/.{1,4}/g)?.join(" ")}
          </code>
        </p>
      </section>
      <form className="grid gap-4" onSubmit={submit}>
        <h2 className="text-sm font-semibold">2. Choose a password and confirm the app</h2>
        {/* Lets password managers save the right account. */}
        <Input name="username" autoComplete="username" value={username} readOnly hidden aria-hidden tabIndex={-1} />
        <Field>
          <FieldLabel>New password</FieldLabel>
          <PasswordInput name="new-password" autoComplete="new-password" minLength={12} maxLength={256} required />
          <FieldDescription>At least 12 characters, without your username.</FieldDescription>
        </Field>
        <Field>
          <FieldLabel>Repeat the password</FieldLabel>
          <PasswordInput name="confirm-password" autoComplete="new-password" maxLength={256} required />
        </Field>
        <CodeField value={code} onChange={setCode} description="The six digits the app shows for this account." />
        {mismatch && <FormError>The two passwords are different.</FormError>}
        {finish.isError && <FormError>{explain(finish.error, MESSAGES)}</FormError>}
        <Button type="submit" disabled={finish.isPending || code.length !== 6}>
          {finish.isPending ? "Saving…" : "Finish setup"}
        </Button>
      </form>
    </AuthPage>
  );
}
