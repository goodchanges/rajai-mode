import { useEffect, useRef, useState } from "react";
import { Icon, SelfieCard } from "../ui";

type Props = {
  name: string;
  error?: string;
  onChange: (file: File | null, error?: string) => void;
};

const formats = ["image/jpeg", "image/png", "image/webp"];

export default function Photo({ name, error, onChange }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const [preview, setPreview] = useState("");

  useEffect(() => {
    if (preview) return () => URL.revokeObjectURL(preview);
  }, [preview]);

  function choose(file: File | null) {
    let issue: string | undefined;
    if (file && !formats.includes(file.type)) issue = "Choose a JPEG, PNG or WebP photo.";
    else if (file && (!file.size || file.size > 5 * 1024 * 1024)) issue = "Choose a non-empty photo up to 5 MB.";
    const selected = issue ? null : file;
    setPreview(selected ? URL.createObjectURL(selected) : "");
    onChange(selected, issue);
  }

  return (
    <section className="panel order-2">
      <div className="mb-5 flex items-center justify-between gap-2">
        <h2 className="section-title"><Icon name="camera" size={22} /> Your photo</h2>
        <span className="note">Optional</span>
      </div>
      <input ref={input} type="file" hidden aria-label="Selfie" accept={formats.join(",")}
        onChange={(e) => {
          const file = e.target.files?.[0];
          if (file) choose(file);
          e.target.value = "";
        }} />
      {preview ? (
        <>
          <SelfieCard url={preview} name={name || "Your name"} />
          <div className="mt-3 flex gap-2">
            <button type="button" className="btn secondary grow" onClick={() => input.current?.click()}>Change photo</button>
            <button type="button" className="btn px-3 text-muted hover:text-ink" onClick={() => choose(null)}>Remove</button>
          </div>
        </>
      ) : (
        <button type="button" onClick={() => input.current?.click()}
          className="flex aspect-[1.8] w-full cursor-pointer flex-col items-center justify-center gap-2 rounded-[20px] border border-dashed border-accent/45 bg-wash px-2 py-4 transition-colors hover:bg-accent/10">
          <span className="mb-1 grid size-12 place-items-center rounded-full bg-accent/15 text-accent">
            <Icon name="upload" size={23} />
          </span>
          <span className="font-semibold text-accent">Upload a photo</span>
          <span className="text-sm text-muted">JPEG, PNG or WebP · Up to 5 MB</span>
        </button>
      )}
      {error && <p className="issue" role="alert">{error}</p>}
      {error && !preview && (
        <button type="button" className="min-h-11 cursor-pointer text-sm text-accent"
          onClick={() => choose(null)}>Continue without a photo</button>
      )}
      <p className="note mt-4">Your photo is shown on your dashboard and alerts. The bot itself joins with its name only.</p>
    </section>
  );
}
