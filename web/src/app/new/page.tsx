"use client";

import { useRouter } from "next/navigation";
import { useRef, useState, type FormEvent } from "react";
import { platformFor, platforms } from "../meeting";
import { Icon } from "../ui";
import Photo from "./photo";
import WakeRules from "./rules";
import { botName, FormError, post, uploadPhoto, type Issues, type Rule } from "./requests";

const invalidLink = "Enter an HTTPS meeting link from Teams, Zoom or Google Meet.";

function Issue({ message }: { message?: string }) {
  return message ? <p className="issue" role="alert">{message}</p> : null;
}

export default function NewMeeting() {
  const router = useRouter();
  const [link, setLink] = useState("");
  const [name, setName] = useState("");
  const [rules, setRules] = useState<Rule[]>([]);
  const [photo, setPhoto] = useState<File | null>(null);
  const [errors, setErrors] = useState<Issues>({});
  const [busy, setBusy] = useState("");
  const uploaded = useRef<string | null>(null);
  const created = useRef<{ payload: string; id: string } | null>(null);
  const platform = platformFor(link.trim());
  const linkError = errors.meeting_url || (link.trim() && !platform ? invalidLink : "");

  function clear(field: string) {
    setErrors((current) => Object.fromEntries(
      Object.entries(current).filter(([key]) => key !== field && !key.startsWith(field + ".")),
    ));
  }

  function showErrors(issues: Issues) {
    setErrors(issues);
    requestAnimationFrame(() => {
      const first = document.querySelector<HTMLElement>("form [aria-invalid=true], form [role=alert]");
      first?.focus({ preventScroll: true });
      first?.scrollIntoView({ block: "center" });
    });
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const fields = new FormData(event.currentTarget);
    const issues: Issues = {};
    if (!platform) issues.meeting_url = invalidLink;
    if (!name.trim()) issues.display_name = "Enter your name.";
    if (errors.selfie_key && !photo) issues.selfie_key = errors.selfie_key;
    rules.forEach((rule, i) => {
      if (rule.text.trim().length < 3) issues["rules." + i + ".text"] = "Use at least three characters.";
    });
    if (Object.keys(issues).length) return showErrors(issues);
    setErrors({});
    try {
      if (photo && !uploaded.current) {
        setBusy("Uploading photo…");
        uploaded.current = await uploadPhoto(photo);
      }
      const payload = {
        source_kind: "live",
        meeting_url: link.trim(),
        passcode: String(fields.get("passcode") ?? "").trim() || null,
        display_name: name.trim(),
        nicknames: String(fields.get("nicknames") ?? "").split(",").map((s) => s.trim()).filter(Boolean),
        selfie_key: uploaded.current,
        rules: rules.map(({ text, level }) => ({ text: text.trim(), level })),
      };
      const serialized = JSON.stringify(payload);
      // If start failed, retry the same meeting unless the user edited the form.
      if (created.current?.payload !== serialized) {
        setBusy("Creating meeting…");
        const meeting = await post<{ meeting_id: string }>("meetings", payload);
        created.current = { payload: serialized, id: meeting.meeting_id };
      }
      const path = "meetings/" + encodeURIComponent(created.current.id);
      setBusy("Joining…");
      await post(path + "/start");
      router.replace("/" + path);
    } catch (error) {
      setBusy("");
      const issues = error instanceof FormError ? error.issues : { form: "Couldn’t reach the server. Try again." };
      if (issues.selfie_key) uploaded.current = null;
      showErrors(issues);
    }
  }

  return (
    <>
      <h1 className="heading mb-2">New meeting</h1>
      <p className="mb-7 max-w-xl text-muted">Paste the link, tell it what matters in your own words, and go back to sleep.</p>
      <form onSubmit={submit} noValidate>
        <fieldset disabled={!!busy} className="flex min-w-0 flex-col gap-5 lg:grid lg:grid-cols-[minmax(0,1.7fr)_minmax(0,1fr)] lg:items-start lg:gap-6">
          <div className="contents lg:flex lg:min-w-0 lg:flex-col lg:gap-6">
            <section className="panel order-1">
              <h2 className="section-title mb-5"><Icon name="video" size={22} /> Meeting details</h2>
              <label className="field" htmlFor="meeting_url">Meeting link</label>
              <div className="relative mt-2">
                <span className="pointer-events-none absolute top-1/2 left-3.5 -translate-y-1/2 text-muted"><Icon name="link" /></span>
                <input className="control pl-11" type="url" inputMode="url" autoComplete="off" required
                  id="meeting_url" name="meeting_url" value={link} spellCheck={false}
                  aria-invalid={!!linkError} placeholder="Paste your meeting link"
                  onChange={(e) => { setLink(e.target.value); clear("meeting_url"); }} />
              </div>
              <Issue message={linkError} />
              {platform && (
                <div role="status" className="mt-2 text-sm text-accent">
                  {platforms[platform]}
                  {platform === "google_meet" && (
                    <p className="note mt-1">Meet only lets the notetaker in when the meeting is hosted from a work or school account.</p>
                  )}
                </div>
              )}
              <div className="mt-5 grid gap-5 sm:grid-cols-2">
                <div>
                  <label className="field" htmlFor="passcode">Passcode <span className="note font-normal">(optional)</span></label>
                  <input className="control mt-2" type="password" autoComplete="off" id="passcode"
                    name="passcode" placeholder="If required" aria-invalid={!!errors.passcode} onChange={() => clear("passcode")} />
                  <Issue message={errors.passcode} />
                </div>
                <div>
                  <p className="field">When</p>
                  <div className="mt-2 flex min-h-12 items-center gap-2.5 rounded-xl border border-accent/40 bg-accent/10 px-3.5 py-3 leading-snug text-accent">
                    <Icon name="clock" /> Join now
                  </div>
                </div>
              </div>
              <h2 className="section-title mt-7 mb-5 border-t border-dashed border-line pt-7"><Icon name="person" size={22} /> Your details</h2>
              <div className="grid gap-5 sm:grid-cols-2">
                <div>
                  <label className="field" htmlFor="display_name">Your name</label>
                  <input className="control mt-2" id="display_name" name="display_name" autoComplete="name"
                    placeholder="Ayush" required maxLength={40} value={name} aria-invalid={!!errors.display_name}
                    onChange={(e) => { setName(e.target.value); clear("display_name"); }} />
                  <Issue message={errors.display_name} />
                </div>
                <div>
                  <label className="field" htmlFor="nicknames">Nicknames <span className="note font-normal">(optional)</span></label>
                  <input className="control mt-2" id="nicknames" name="nicknames" placeholder="Separate with commas"
                    aria-invalid={!!errors.nicknames} onChange={() => clear("nicknames")} />
                  <Issue message={errors.nicknames} />
                </div>
              </div>
              <p className="note mt-4 flex items-start gap-2 wrap-anywhere">
                <span className="mt-0.5 text-accent"><Icon name="spark" size={17} /></span>
                <span>The bot will join as <strong className="font-medium text-accent">&quot;{botName(name)}&quot;</strong></span>
              </p>
            </section>
            <WakeRules rules={rules} errors={errors} onChange={(next) => { setRules(next); clear("rules"); }} />
          </div>
          <div className="contents lg:sticky lg:top-6 lg:flex lg:min-w-0 lg:flex-col lg:gap-5">
            <Photo name={name.trim()} error={errors.selfie_key} onChange={(file, issue) => {
              uploaded.current = null;
              setPhoto(file);
              clear("selfie_key");
              if (issue) setErrors((current) => ({ ...current, selfie_key: issue }));
            }} />
            <div className="order-4">
              <button type="submit" disabled={!!busy} className="action primary">
                {busy || "Join now"}
              </button>
              <Issue message={errors.form} />
            </div>
          </div>
        </fieldset>
      </form>
    </>
  );
}
