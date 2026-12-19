import type { ReactNode } from "react";
import { Icon } from "../../ui";
import type { Summary } from "../../meeting";

type SectionProps = {
  icon: "check" | "question" | "calendar" | "note" | "spark";
  title: string;
  items: ReactNode[];
};

function Section({ icon, title, items }: SectionProps) {
  if (!items.length) return null;
  return (
    <section className="px-5 py-5 sm:px-7">
      <h2 className="section-title text-lg"><Icon name={icon} />{title}</h2>
      <ul className="mt-3 list-disc space-y-2 pl-5 leading-relaxed text-slate-100 marker:text-accent/70">
        {items.map((item, index) => <li key={index} className="pl-1">{item}</li>)}
      </ul>
    </section>
  );
}

export default function MeetingSummary({ summary }: { summary: Summary }) {
  return (
    <article className="panel divide-y divide-white/10 overflow-hidden p-0 wrap-anywhere sm:p-0">
      {summary.tldr && (
        <section className="bg-linear-to-br from-accent/10 to-transparent p-5 sm:p-7">
          <h2 className="section-title text-accent"><Icon name="spark" size={22} />TL;DR</h2>
          <p className="mt-3 leading-relaxed text-pretty sm:text-lg sm:leading-relaxed">{summary.tldr}</p>
        </section>
      )}
      <Section icon="check" title="Tasks for you" items={summary.tasks_for_you?.map(({ task, due }) => (
        <>{task}{due && <span className="ml-2 inline-block text-sm font-medium text-amber-200">Due {due}</span>}</>
      )) ?? []} />
      <Section icon="question" title="Questions for you" items={summary.questions_for_you?.map(({ question, asked_by }) => (
        <>{question}{asked_by && <span className="note ml-2 inline-block">Asked by {asked_by}</span>}</>
      )) ?? []} />
      <Section icon="calendar" title="Deadlines" items={summary.deadlines?.map(({ what, when }) => (
        <>{what} <span className="ml-1 font-medium text-amber-200">{when}</span></>
      )) ?? []} />
      <Section icon="note" title="Decisions" items={summary.decisions ?? []} />
      <Section icon="spark" title="Highlights" items={summary.highlights ?? []} />
    </article>
  );
}
