import {
  Alert,
  AlertDescription,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  Field,
  FieldDescription,
  FieldLabel,
  OTPInput,
  OTPInputGroup,
  OTPInputSlot,
} from "@publikit/ui";
import type { ReactNode } from "react";

import spiral from "../../../brand/3-ikon/babilus-ikon-beyaz.svg";
import { ApiError } from "./api";
import { Appearance, Brand } from "./Appearance";

export function AuthPage({
  title,
  description,
  children,
}: {
  title: string;
  description: ReactNode;
  children: ReactNode;
}) {
  return (
    <main className="login-page">
      <div className="login-bar">
        <Brand />
        <div className="flex items-center gap-3">
          <a className="sub-link" href="/status">System status</a>
          <Appearance />
        </div>
      </div>
      <div className="login-layout">
        <div className="login-art" aria-hidden="true">
          <img className="login-mark" src={spiral} alt="" />
          <div>
            <p>Babilus Console</p>
            <strong>Manage access.<br />Monitor every job.</strong>
          </div>
        </div>
        <div className="login-form">
          <Card>
            <CardHeader>
              <h1 data-slot="card-title">{title}</h1>
              <CardDescription>{description}</CardDescription>
            </CardHeader>
            <CardContent className="grid gap-4">{children}</CardContent>
          </Card>
        </div>
      </div>
    </main>
  );
}

export function CodeField({
  value,
  onChange,
  description,
}: {
  value: string;
  onChange: (code: string) => void;
  description: string;
}) {
  return (
    <Field>
      <FieldLabel>Authenticator code</FieldLabel>
      <OTPInput
        maxLength={6}
        pattern="digits"
        passwordManagerPolicy="allow"
        value={value}
        onValueChange={(code) => onChange(code)}
        required
      >
        <OTPInputGroup>
          {Array.from({ length: 6 }, (_, index) => (
            <OTPInputSlot key={index} index={index} />
          ))}
        </OTPInputGroup>
      </OTPInput>
      <FieldDescription>{description}</FieldDescription>
    </Field>
  );
}

export function FormError({ children }: { children: ReactNode }) {
  return (
    <Alert variant="destructive" role="alert">
      <AlertDescription>{children}</AlertDescription>
    </Alert>
  );
}

function wait(seconds = 60) {
  if (seconds < 60) return `${seconds} seconds`;
  const minutes = Math.ceil(seconds / 60);
  return minutes === 1 ? "a minute" : `${minutes} minutes`;
}

/** Explains failures that sign-in and setup share. `messages` covers the codes of one form. */
export function explain(error: Error, messages: Record<string, string> = {}): string {
  if (!(error instanceof ApiError)) return "The gateway cannot be reached. Check the connection and try again.";
  const specific = error.code && messages[error.code];
  if (specific) return specific;
  switch (error.code) {
    case "SIGN_IN_LIMITED":
      return `Too many attempts. Try again in ${wait(error.retryAfter)}.`;
    case "ORIGIN_REJECTED":
      return `The gateway does not accept this address. Add ${window.location.origin} to CONSOLE_ORIGIN.`;
    case "AUTH_BACKEND_UNAVAILABLE":
      return "Sign-in is unavailable right now. Try again shortly.";
    default:
      return error.message;
  }
}
