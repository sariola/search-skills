// The SDK publishes inputSchema but does not validate tools/call on the server.
const text = { type: "string", pattern: "\\S" };
const namePattern = "^[a-zA-Z0-9_-]{1,64}$";
const choice = {
  type: "object", propertyNames: text, additionalProperties: text, minProperties: 2, maxProperties: 255,
};
const score = { type: "array", items: text, minItems: 2, maxItems: 10 };
const noul = {
  type: "object", properties: { true: text, false: text }, required: ["true", "false"],
  additionalProperties: false,
};

export const decisionsSchema = {
  type: "object",
  description: "Ask 1–100 questions about the results. noul is yes/no, choice selects a label, score rates ordered levels. Answers can be refusals. Unavailable with HIPAA.",
  required: ["questions"],
  additionalProperties: false,
  properties: {
    decisionPrompt: { ...text, maxLength: 5000 },
    questions: {
      type: "object", propertyNames: { pattern: namePattern }, minProperties: 1, maxProperties: 100,
      additionalProperties: {
        oneOf: Object.entries({ noul, choice, score }).map(([type, criteria]) => ({
          type: "object",
          properties: { type: { const: type }, instructions: text, criteria },
          required: type === "noul" ? ["type", "instructions"] : ["type", "instructions", "criteria"],
          additionalProperties: false,
        })),
      },
    },
  },
};

function record(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && !!v && !Array.isArray(v);
}
function nonblank(v: unknown): v is string {
  return typeof v === "string" && v.trim().length > 0;
}

export function decisionsError(value: unknown, compliance?: string): string | undefined {
  if (value === undefined) return;
  if (compliance === "hipaa") return "Decisions are unavailable with HIPAA compliance.";
  if (!record(value) || !record(value.questions) ||
      Object.keys(value).some(k => k !== "decisionPrompt" && k !== "questions")) {
    return "decisions must contain questions and an optional decisionPrompt.";
  }
  if ("decisionPrompt" in value && (!nonblank(value.decisionPrompt) || [...value.decisionPrompt].length > 5000)) {
    return "decisionPrompt requires 1–5000 characters.";
  }
  const questions = Object.entries(value.questions);
  if (!questions.length || questions.length > 100) return "Provide 1–100 decision questions.";
  let total = 0;
  for (const [name, q] of questions) {
    if (!new RegExp(namePattern).test(name) || !record(q) || !nonblank(q.instructions) ||
        Object.keys(q).some(k => !["type", "instructions", "criteria"].includes(k))) {
      return "Invalid decision name, fields or instructions.";
    }
    const c = q.criteria;
    let labels: unknown[];
    if (q.type === "noul" && !("criteria" in q)) labels = [];
    else if (q.type === "score" && Array.isArray(c) && c.length >= 2 && c.length <= 10) labels = c;
    else if (record(c) && (
      (q.type === "choice" && Object.keys(c).length >= 2 && Object.keys(c).length <= 255) ||
      (q.type === "noul" && Object.keys(c).length === 2 && "true" in c && "false" in c)
    )) labels = [...Object.keys(c), ...Object.values(c)];
    else return "Invalid decision type or criteria for " + name;
    if (!labels.every(nonblank)) return "Blank or invalid criterion for " + name;
    const size = name.length + [...q.instructions].length + labels.reduce((n, s) => n + [...s].length, 0);
    total += size;
    if (size > 5000 || total > 15000) return "Limit decisions to 5000 characters each and 15000 overall.";
  }
}
