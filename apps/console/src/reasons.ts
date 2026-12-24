const REFUSED: Record<string, string> = {
  NOT_APPROVED: "The operator has not approved this model for capabilities.",
  TASK_NOT_APPROVED: "The operator has not approved this model for text generation, which this capability needs.",
  STRUCTURED_OUTPUT_REQUIRED: "The operator has not confirmed that this model can return structured output.",
  TOOLS_NOT_ALLOWED: "This model is set up with tools, and this capability allows none.",
  NOT_REGISTERED: "This model is not in the registry as a text model.",
};

export const FAILED: Record<string, string> = {
  GLOSSARY_REQUIRED: "Evaluation needs a glossary, and none is active. Nothing was sent to the model.",
  INFERENCE_FAILED: "The model did not return an answer.",
  INVALID_REQUEST: "The gateway refused this text. Check the title and body.",
  MODEL_MISMATCH: "The gateway could not confirm that this model answered, so the answer was dropped.",
  MODEL_UNAVAILABLE: "This model is paused after repeated failures. Try again in a few minutes.",
  SCHEMA_VALIDATION_FAILED: "The model answered, but the answer broke the rules of the capability and was refused.",
  TARGET_NOT_ALLOWED: "The operator no longer allows this model. Nothing was sent to it.",
  TIMEOUT: "The model did not answer in time.",
};

export const reason = (code = "") => REFUSED[code] ?? "The operator has not approved this model.";
