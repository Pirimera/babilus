import type { Thinking } from "./api";

const REFUSED: Record<string, string> = {
  INVALID_SETTINGS: "The thinking settings of this target are incomplete or out of range.",
  NOT_APPROVED: "The operator has not approved this model for capabilities.",
  TASK_NOT_APPROVED: "The operator has not approved this model for text generation, which this capability needs.",
  STRUCTURED_OUTPUT_REQUIRED: "The operator has not confirmed that this model can return structured output.",
  TOOLS_NOT_ALLOWED: "This model is set up with tools, and this capability allows none.",
  NOT_REGISTERED: "This model is not in the registry as a text model.",
};

export const FAILED: Record<string, string> = {
  GLOSSARY_REQUIRED: "Evaluation needs a glossary, and none is active. Nothing was sent to the model.",
  GPU_BUSY: "Normal work needed the device, so this call was given up. Run it again later.",
  INFERENCE_FAILED: "The model did not return an answer.",
  INVALID_REQUEST: "The gateway refused this text. Check the title and body.",
  MODEL_MISMATCH: "The gateway could not confirm that this model answered, so the answer was dropped.",
  MODEL_UNAVAILABLE: "This model is paused after repeated failures. Try again in a few minutes.",
  OUTPUT_LIMIT_REACHED: "The output limit was used up by thinking before the answer was complete.",
  SCHEMA_VALIDATION_FAILED: "The model answered, but the answer broke the rules of the capability and was refused.",
  TARGET_NOT_ALLOWED: "The operator no longer allows this model. Nothing was sent to it.",
  THINKING_UNAVAILABLE: "The engine did not confirm that the model was thinking, so there is no accepted answer.",
  TIMEOUT: "The model did not answer in time.",
};

/** The operator chooses the name of a target, so the setting always stands next to it. */
export const named = ({ model, thinking }: { model: string; thinking?: Thinking }) =>
  thinking ? `${model} (thinking on)` : model;

export const settings = (thinking?: Thinking) =>
  thinking
    ? `Runs ${thinking.model} with thinking, up to ${thinking.max_tokens} output tokens and ${thinking.max_seconds} seconds per call. `
    : "";

export const reason = (code = "") => REFUSED[code] ?? "The operator has not approved this model.";
