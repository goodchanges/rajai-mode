import { Icon } from "../ui";
import type { Issues, Rule } from "./requests";

const examples: Rule[] = [
  { text: "Call me if anyone asks for my update", level: "call" },
  { text: "Notify me if the client talks about budget", level: "notify" },
  { text: "Call me if a deadline changes", level: "call" },
];

type Props = { rules: Rule[]; errors: Issues; onChange: (rules: Rule[]) => void };

export default function WakeRules({ rules, errors, onChange }: Props) {
  const full = rules.length >= 10;

  function edit(index: number, change: Partial<Rule>) {
    onChange(rules.map((rule, i) => i === index ? { ...rule, ...change } : rule));
  }

  return (
    <section className="panel order-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="section-title"><Icon name="bell" size={22} /> Wake rules</h2>
        <span className="note">{rules.length} / 10</span>
      </div>
      {!rules.length && (
        <p className="note mt-3">No rules: I&apos;ll wake you for anything you&apos;d regret missing.</p>
      )}
      {rules.map((rule, i) => {
        const textError = errors["rules." + i + ".text"];
        const levelError = errors["rules." + i + ".level"];
        return (
          <div key={i} className="mt-4 grid grid-cols-[1fr_auto] items-start gap-2 sm:grid-cols-[minmax(0,1fr)_10rem_auto]">
            <div className="col-span-2 sm:col-auto">
              <textarea className="control resize-y [field-sizing:content]" rows={1}
                aria-label={"Rule " + (i + 1)} value={rule.text}
                placeholder="When should I wake you?" maxLength={300} required
                aria-invalid={!!textError} onChange={(e) => edit(i, { text: e.target.value })} />
              {textError && <p className="issue" role="alert">{textError}</p>}
            </div>
            <div>
              <select className="control" aria-label={"Level for rule " + (i + 1)}
                value={rule.level} aria-invalid={!!levelError}
                onChange={(e) => edit(i, { level: e.target.value as Rule["level"] })}>
                <option value="call">Call me</option>
                <option value="notify">Notify me</option>
                <option value="summary">Summary only</option>
              </select>
              {levelError && <p className="issue" role="alert">{levelError}</p>}
            </div>
            <button type="button" className="grid size-12 cursor-pointer place-items-center rounded-xl text-muted transition-colors hover:bg-madder/10 hover:text-danger"
              aria-label={"Remove rule " + (i + 1)} onClick={() => onChange(rules.filter((_, j) => j !== i))}>
              <Icon name="close" />
            </button>
          </div>
        );
      })}
      {errors.rules && <p role="alert" className="issue">{errors.rules}</p>}
      <button type="button" className="mt-3 flex min-h-11 cursor-pointer items-center gap-1.5 font-semibold text-accent hover:text-ink disabled:cursor-default disabled:opacity-50"
        disabled={full} onClick={() => onChange([...rules, { text: "", level: "call" }])}>
        <Icon name="plus" size={18} /> Add rule
      </button>
      <p className="note mt-4 border-t border-dashed border-line pt-5">Try one of these, or write your own.</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {examples.map((example) => (
          <button key={example.text} type="button" disabled={full}
            className="inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded-xl border border-line bg-wash px-3 py-2 text-left text-sm leading-snug text-fg transition-[border-color,transform] duration-150 hover:border-accent active:scale-[0.97] disabled:cursor-default disabled:opacity-50 motion-reduce:active:scale-100"
            onClick={() => onChange([...rules, example])}>
            <Icon name="plus" size={16} />{example.text}
          </button>
        ))}
      </div>
    </section>
  );
}
