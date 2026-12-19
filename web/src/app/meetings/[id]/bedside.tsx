import { useEffect, useRef, useState } from "react";
import { JoinActions } from "../../alerts/[meetingId]/[alertId]/alert-actions";
import { type Meeting, platformFor, platforms, StatusChip } from "../../meeting";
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
  return (
    <time className="my-4 block text-[clamp(3rem,16vw,5.5rem)] leading-tight font-light tracking-tight text-[#a09cbc] tabular-nums">
      {now.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" })}
    </time>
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
    <div className={"relative flex h-full flex-col overflow-y-auto overscroll-contain " +
      (call ? "bg-[#850d25] text-white" : "bg-[#04050b] text-[#928fa8]")}>
      {call && (
        <div aria-hidden="true" className="pointer-events-none fixed inset-0 bg-[radial-gradient(ellipse_at_50%_35%,#dd3145,#aa0e25_60%,#780c22)] motion-safe:animate-pulse" />
      )}
      <div className="relative m-auto w-full max-w-md px-5 py-8 text-center">
        {!call && (
          <>
            <h2 className="flex items-center justify-center gap-2 text-xs font-semibold tracking-[0.18em] uppercase">
              <Moon />Bedside mode
            </h2>
            <Clock />
            <p className="mb-5 text-lg leading-relaxed">
              Listening to {name}…<br />I&apos;ll wake you if you&apos;re needed
            </p>
            <StatusChip meeting={meeting} />
          </>
        )}
        {meeting.source_kind !== "live" && <span className="ml-2 text-sm font-medium">Replay</span>}
        {current && (
          <section role="alert" className={call ? "space-y-5" : "panel mt-7 space-y-3 text-left text-white"}>
            <div className={"flex items-center gap-2 text-sm font-semibold " + (call ? "justify-center" : "text-accent")}>
              <Icon name="bell" />{call ? "You're needed" : "Notification"}
            </div>
            <h2 className={"font-semibold tracking-tight wrap-anywhere " + (call ? "text-3xl" : "text-xl")}>
              {current.reason}
            </h2>
            {transcript && <blockquote className="text-lg leading-relaxed wrap-anywhere text-white/90">“{transcript}”</blockquote>}
            {retry && <button className="action secondary" onClick={retry}>Tap to hear the alert</button>}
            <div className="space-y-3 pt-2">
              {call && meeting.meeting_url && platformFor(meeting.meeting_url) && (
                <JoinActions url={meeting.meeting_url} meetingPath={path} stopAudio={stop} />
              )}
              <button className={"action " + (call ? "bg-white text-[#820f24]" : "secondary")}
                onClick={() => { stop(); dismiss(); }}>
                {call ? "Stop alarm" : "Dismiss"}
              </button>
            </div>
          </section>
        )}
        {reconnecting && <p role="status" className="mt-4 text-sm text-amber-200">Reconnecting…</p>}
        {!call && (
          <p className="mx-auto mt-7 max-w-72 text-sm leading-relaxed">
            {fallback ? "Keep this screen on: Settings → Display & Brightness → Auto-Lock → Never"
              : "Leave this screen open and your volume up."}
          </p>
        )}
        <button onClick={disarm} className="mt-4 min-h-12 cursor-pointer px-5 text-sm underline underline-offset-4">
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
          className="fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none overflow-hidden bg-[#04050b] p-0 text-white">
          {ended ? (
            <div className="flex h-full flex-col items-center justify-center gap-6 p-6 text-center">
              <Icon name="check" size={40} />
              <h2 role="status" className="text-2xl font-medium">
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
