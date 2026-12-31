import {
  Alert,
  AlertDescription,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Field,
  FieldDescription,
  FieldLabel,
  OTPInput,
  OTPInputGroup,
  OTPInputSlot,
} from "@publikit/ui";
import type { ReactNode } from "react";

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
        <Appearance />
      </div>
      <div className="login-layout">
        <div className="login-art" aria-hidden="true">
          <div className="weave">
            {Array.from({ length: 19 }, (_, i) => (
              <i key={i} style={{ transform: "rotate(" + (i * 5 - 40) + "deg) translateY(" + (i * 5 - 45) + "px)" }} />
            ))}
          </div>
          <p>Model operations</p>
          <strong>
            Evaluate models.
            <br />
            Manage access.
            <br />
            Monitor every job.
          </strong>
        </div>
        <div className="login-form">
          <h1>Babilus console</h1>
          <Card>
            <CardHeader>
              <CardTitle>{title}</CardTitle>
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
