export type Rule = { text: string; level: "call" | "notify" | "summary" };
export type Issues = Record<string, string>;

type ValidationError = { loc: (string | number)[]; msg: string };

export class FormError extends Error {
  constructor(public issues: Issues) {
    super("Check the meeting details.");
  }
}

export function botName(value: string) {
  // Match build_bot_name for the preview. Only the API sets the bot's name.
  const name = value.replace(/[^\p{L}\p{Nd} '_@.-]/gu, "").trim().replace(/ +/g, " ");
  return (name || (value.trim() ? "Someone" : "Your name")) + " - AI notetaker";
}

function validationIssues(errors: ValidationError[]): Issues {
  const issues: Issues = {};
  for (const { loc, msg } of errors) {
    const [, field, index, part] = loc;
    let key = String(field ?? "meeting_url");
    if (field === "rules" && typeof index === "number") {
      key = "rules." + index + "." + (part ?? "text");
    } else if (field === "content_type") {
      key = "selfie_key";
    } else if (!["meeting_url", "passcode", "display_name", "nicknames", "selfie_key", "rules"].includes(key)) {
      key = "form";
    }
    issues[key] = msg.replace(/^Value error,\s*/, "");
  }
  return issues;
}

export async function post<T>(path: string, data?: object): Promise<T> {
  const response = await fetch("/api/backend/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: data ? JSON.stringify(data) : undefined,
  });
  const result = await response.json();
  if (!response.ok) {
    if (response.status === 422 && Array.isArray(result.detail)) {
      throw new FormError(validationIssues(result.detail));
    }
    const field = path === "uploads/selfie" ? "selfie_key" : "form";
    throw new FormError({
      [field]: typeof result.detail === "string" ? result.detail : "Something went wrong. Try again.",
    });
  }
  return result;
}

type Upload = { url: string; fields: Record<string, string>; key: string };

export async function uploadPhoto(photo: File) {
  const signed = await post<Upload>("uploads/selfie", { content_type: photo.type });
  const body = new FormData();
  for (const [field, value] of Object.entries(signed.fields)) body.append(field, value);
  // S3 requires the file last. Only the signed fields and file leave the application.
  body.append("file", photo);
  const response = await fetch(signed.url, {
    method: "POST", body, credentials: "omit", redirect: "error", referrerPolicy: "no-referrer",
  }).catch(() => null);
  if (!response?.ok) {
    throw new FormError({ selfie_key: "Couldn’t upload the photo. Try again or remove it." });
  }
  return signed.key;
}
