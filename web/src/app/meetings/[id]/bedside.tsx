import { useEffect, useRef, useState } from "react";
import { JoinActions } from "../../alerts/[meetingId]/[alertId]/alert-actions";
import { type Meeting, platformFor, platforms, StatusChip } from "../../meeting";
import { PrintBand } from "../../art";
import { Icon } from "../../ui";
import { armAudio } from "./bedside-audio";
import { type Session, useBedsideAlerts, useRinging } from "./use-bedside-alerts";
import type { Alert } from "./use-meeting";

type Props = {
  meeting: Meeting;
  path: string;
  alerts: Alert[] | null;
  reconnecting: boolean;
  session: Session | null;
  setSession: (session: Session | null) => void;
};

function Moon() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24" fill="none"
      stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d="M20.5 14A9 9 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z" />
      <path d="M17 2v6m-3-3h6m1 4v2m-1-1h2" />
    </svg>
  );
}

function useScreenLock() {
  const [fallback, setFallback] = useState(false);
  useEffect(() => {
    let lock: WakeLockSentinel | undefined;
    let generation = 0;
    function release() {
      generation++;
      void lock?.release();
      lock = undefined;
    }
    async function request() {
      release();
      if (document.hidden) return;
      const attempt = generation;
      try {
        const next = await navigator.wakeLock.request("screen");
        if (attempt !== generation) {
          await next.release();
          return;
        }
        lock = next;
        setFallback(false);
        next.addEventListener("release", () => {
          if (attempt === generation) setFallback(true);
        });
      } catch {
        if (attempt === generation) setFallback(true);
      }
    }
    void request();
    document.addEventListener("visibilitychange", request);
    return () => {
      document.removeEventListener("visibilitychange", request);
      release();
    };
  }, []);
  return fallback;
}

function Clock() {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  const parts = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).formatToParts(now);
  const time = parts.filter((part) => part.type !== "dayPeriod").map((part) => part.value).join("").trim();
  const period = parts.find((part) => part.type === "dayPeriod")?.value;
  return (
    <div className="relative my-8">
      <div aria-hidden="true" className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">
        <div className="breathe size-[clamp(15rem,72vw,22rem)] rounded-full bg-[radial-gradient(circle,#3a4a8f_0%,#26346b66_40%,transparent_70%)]" />
      </div>
      <time dateTime={now.toISOString()} className="relative block font-serif leading-none whitespace-nowrap text-[#c3cbf5] tabular-nums">
        <span className="text-[clamp(4.5rem,24vw,7.5rem)]">{time}</span>
        {period && <span className="ml-2 text-[clamp(1.25rem,6vw,1.75rem)]">{period}</span>}
      </time>
    </div>
  );
}

function Listening({ meeting, path, alerts, reconnecting, session, disarm }:
  Omit<Props, "session" | "setSession"> & { session: Session; disarm: () => void }) {
  const fallback = useScreenLock();
  const { current, dismiss } = useBedsideAlerts(session, meeting.meeting_id, alerts);
  const { quote, stop, retry } = useRinging(session.audio, path, current);
  const transcript = quote || (current && alerts?.find((item) => item.alert_id === current.alert_id)?.quote);
  const call = current?.level === "call";
  const platform = meeting.platform ?? platformFor(meeting.meeting_url ?? "");
  const name = platform ? platforms[platform] : "the meeting";

  return (
    <div className={"relative flex h-full flex-col overflow-x-hidden overflow-y-auto overscroll-contain " +
      (call ? "on-alarm bg-madder text-white" : "bg-night text-[#a9b3cc]")}>
      {call ? (
        <div aria-hidden="true" className="pointer-events-none fixed inset-0 bg-[radial-gradient(ellipse_at_50%_30%,#cf4a3f,#b5332a_45%,#8a231d)]" />
      ) : (
        <div aria-hidden="true" className="pointer-events-none fixed inset-0 overflow-hidden">
          <div className="drift absolute -top-1/4 -left-1/4 h-2/3 w-[150%] rounded-full bg-[radial-gradient(ellipse,#26346b80,transparent_65%)] blur-2xl" />
          <PrintBand className="absolute inset-x-0 bottom-0" opacity={0.08} />
        </div>
      )}
      <div className="relative m-auto w-full max-w-md px-5 py-10 text-center">
        {!call && (
          <>
            <h2 className="flex items-center justify-center gap-2 text-sm font-medium text-[#c3cbf5]">
              <Moon />Bedside mode
            </h2>
            <Clock />
            <p className="mx-auto mb-6 max-w-xs text-lg leading-relaxed text-pretty">
              Listening to {name}. I&apos;ll wake you if you&apos;re needed.
            </p>
            <StatusChip meeting={meeting} />
            {meeting.source_kind !== "live" && <span className="ml-2 text-sm font-medium">Replay</span>}
          </>
        )}
        {current && (
          <section role="alert" className={call ? "space-y-5" : "panel line-in mt-7 space-y-3 text-left text-fg"}>
            <div className={"flex items-center gap-2 text-sm font-semibold " + (call ? "justify-center" : "text-accent")}>
              {call ? (
                <span className="relative mb-4 grid size-16 place-items-center">
                  <span aria-hidden="true" className="pulse-ring absolute inset-0 rounded-full border-2 border-white/70" />
                  <span aria-hidden="true" className="pulse-ring absolute inset-0 rounded-full border-2 border-white/70" />
                  <span className="relative grid size-16 place-items-center rounded-full bg-white text-madder shadow-[0_0_0_10px_#ffffff26]">
                    <Icon name="phone" size={30} />
                  </span>
                </span>
              ) : <><Icon name="bell" />Notification</>}
            </div>
            {call && <p className="text-sm font-semibold text-white/85">You&apos;re needed</p>}
            <h2 className={"font-serif wrap-anywhere text-balance " + (call ? "text-[2.1rem] leading-[1.12] text-white" : "text-xl leading-snug")}>
              {current.reason}
            </h2>
            {transcript && (
              <blockquote className={"leading-relaxed wrap-anywhere " + (call ? "rounded-xl bg-black/20 px-4 py-3 text-lg text-white/95" : "text-muted")}>
                “{transcript}”
              </blockquote>
            )}
            {retry && <button className="action secondary" onClick={retry}>Tap to hear the alert</button>}
            <div className="space-y-3 pt-2">
              {call && meeting.meeting_url && platformFor(meeting.meeting_url) && (
                <JoinActions url={meeting.meeting_url} meetingPath={path} stopAudio={stop} />
              )}
              <button className="action secondary"
                onClick={() => { stop(); dismiss(); }}>
                {call ? "Stop alarm" : "Dismiss"}
              </button>
            </div>
          </section>
        )}
        {reconnecting && <p role="status" className="mt-4 text-sm text-live">Reconnecting…</p>}
        {!call && (
          <p className="mx-auto mt-8 max-w-72 text-sm leading-relaxed">
            {fallback ? "Keep this screen on: Settings → Display & Brightness → Auto-Lock → Never"
              : "Leave this screen open and your volume up."}
          </p>
        )}
        <button onClick={disarm} className={"mt-4 min-h-12 cursor-pointer rounded-xl px-5 text-sm underline underline-offset-4 " + (call ? "text-white/85" : "text-[#a9b3cc]")}>
          Disarm
        </button>
      </div>
    </div>
  );
}

export default function Bedside({ session, setSession, ...props }: Props) {
  const { meeting, alerts } = props;
  const dialog = useRef<HTMLDialogElement>(null);
  const seen = useRef(new Set<string>());
  const [error, setError] = useState(false);
  const available = meeting.status === "joining" || meeting.status === "live";
  const ended = meeting.status === "ended";
  const audio = available ? session?.audio : null;

  function disarm() {
    setSession(null);
  }

  function arm() {
    setError(false);
    try {
      const audio = armAudio();
      for (const alert of alerts ?? []) seen.current.add(alert.alert_id);
      setSession({ audio, since: Date.now(), seen: seen.current });
    } catch {
      setError(true);
    }
  }

  useEffect(() => {
    if (!audio) return;
    let active = true;
    audio.ready.catch(() => {
      if (!active) return;
      setError(true);
      setSession(null);
    });
    return () => {
      active = false;
      audio.dispose();
    };
  }, [audio, setSession]);

  const show = !!session && (available || ended);
  useEffect(() => {
    if (!session) return;
    const modal = dialog.current;
    if (!show || !modal) {
      setSession(null);
      return;
    }
    modal.showModal();
    return () => modal.close();
  }, [session, show, setSession]);

  if (!available && !show) return null;

  return (
    <div className="w-full md:w-auto">
      {available && (
        <button onClick={arm} className="action primary px-5">
          <Moon />Going to sleep: arm the alarm
        </button>
      )}
      {error && <p className="issue" role="alert">Couldn’t start the alarm. Allow audio and try again.</p>}
      {session && (
        <dialog ref={dialog} aria-label="Bedside mode" onCancel={disarm}
          className="night lights-out fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none overflow-hidden bg-night p-0 text-fg">
          {ended ? (
            <div className="flex h-full flex-col items-center justify-center gap-6 p-6 text-center">
              <span className="text-turmeric"><Icon name="check" size={40} /></span>
              <h2 role="status" className="font-serif text-2xl text-balance">
                {meeting.summary_error ? "Meeting ended. Your transcript is saved." : "Meeting ended. Your summary is ready"}
              </h2>
              <button onClick={disarm} className="btn primary">
                {meeting.summary_error ? "View meeting" : "View summary"}
              </button>
            </div>
          ) : (
            <Listening {...props} session={session} disarm={disarm} />
          )}
        </dialog>
      )}
    </div>
  );
}
