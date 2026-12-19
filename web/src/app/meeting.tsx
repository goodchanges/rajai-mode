import { Icon } from "./ui";

export const platforms = { teams: "Teams", zoom: "Zoom", google_meet: "Google Meet" };

export function platformFor(link: string): keyof typeof platforms | null {
  try {
    if (!/^https:\/\//i.test(link) || /[\\\s]/.test(link)) return null;
    const { hostname, username, password } = new URL(link);
    if (username || password) return null;
    if (["teams.live.com", "teams.microsoft.com", "teams.cloud.microsoft"].includes(hostname)) return "teams";
    if (hostname === "meet.google.com") return "google_meet";
    if (/^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)*zoom\.us$/.test(hostname)) return "zoom";
  } catch {
    return null;
  }
  return null;
}

const statuses = {
  scheduled: ["Scheduled", "border border-accent/40 text-accent"],
  joining: ["Joining", "border border-accent/40 text-accent"],
  waiting: ["Waiting to be admitted", "border border-accent text-accent"],
  live: ["Live", "bg-turmeric/25 text-live"],
  ended: ["Ended", "bg-wash text-fg/60"],
  failed: ["Failed", "bg-madder/12 text-danger"],
  cancelled: ["Cancelled", "bg-wash text-fg/60"],
};

export type Summary = {
  tldr: string;
  tasks_for_you: { task: string; due: string | null }[];
  questions_for_you: { question: string; asked_by: string | null }[];
  deadlines: { what: string; when: string }[];
  decisions: string[];
  highlights: string[];
};

export type Meeting = {
  meeting_id: string;
  display_name: string;
  bot_name: string;
  meeting_url: string | null;
  platform: keyof typeof platforms | null;
  start_at: string | null;
  created_at: string;
  status: Exclude<keyof typeof statuses, "waiting">;
  vexa_status: string | null;
  selfie_url?: string;
  source_kind: "live" | "replay_transcript" | "replay_audio";
  error: string | null;
  replay_name: string | null;
  summary?: Summary | null;
  summary_error: string | null;
};

export function StatusChip({ meeting }: { meeting: Meeting }) {
  const waiting = meeting.status === "joining" && meeting.vexa_status === "awaiting_admission";
  const [label, color] = statuses[waiting ? "waiting" : meeting.status];
  return (
    <span className={"inline-flex w-fit items-center gap-2 rounded-full px-3 py-1.5 text-[13px] font-medium " + color}>
      <span className={"size-1.5 rounded-full " + (meeting.status === "live" ? "bg-turmeric motion-safe:animate-pulse" : "bg-current")} />
      {label}
    </span>
  );
}

export function MeetingTitle({ meeting }: { meeting: Meeting }) {
  const platform = meeting.platform ?? platformFor(meeting.meeting_url ?? "");
  const date = meeting.start_at ?? meeting.created_at;
  const replay = meeting.source_kind !== "live";
  return (
    <div className="flex min-w-0 items-center gap-3.5">
      <div className="grid size-12 shrink-0 place-items-center rounded-xl bg-accent/10 text-accent">
        <Icon name="video" size={23} />
      </div>
      <div>
        <h2 className="font-serif text-lg">
          {platform ? platforms[platform] : "Meeting"}{replay && " · Replay"}
        </h2>
        <time className="text-sm text-muted" dateTime={date}>
          {new Date(date).toLocaleString(undefined, {
            month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit",
          })}
        </time>
      </div>
    </div>
  );
}
