import { useEffect, useId, useRef } from "react";
import { Icon } from "../../../ui";

type Props = {
  reason: string;
  quote: string;
  onPlay: () => void;
  onStop: () => void;
};

export default function TapToPlay({ reason, quote, onPlay, onStop }: Props) {
  const dialog = useRef<HTMLDialogElement>(null);
  const description = useId();
  const prompt = "Tap anywhere to hear the alert";

  useEffect(() => {
    const modal = dialog.current!;
    modal.showModal();
    return () => modal.close();
  }, []);

  return (
    <dialog ref={dialog} onCancel={onStop} aria-label="Meeting alert"
      className="on-alarm fixed inset-0 m-0 h-dvh max-h-none w-full max-w-none overflow-hidden bg-madder p-0 text-white">
      <button type="button" onClick={onPlay} aria-label={prompt} aria-describedby={description}
        className="relative block h-full w-full cursor-pointer text-center"
        style={{ outlineOffset: "-6px" }}>
        <span aria-hidden="true"
          className="absolute inset-0 bg-[radial-gradient(ellipse_at_50%_30%,#cf4a3f,#b5332a_45%,#8a231d)]" />
        <span className="relative flex h-full flex-col overflow-y-auto overscroll-contain px-6 py-12">
          <span className="m-auto block w-full max-w-md">
            <span className="relative mx-auto mb-9 grid size-20 place-items-center">
              <span aria-hidden="true" className="pulse-ring absolute inset-0 rounded-full border-2 border-white/70" />
              <span aria-hidden="true" className="pulse-ring absolute inset-0 rounded-full border-2 border-white/70" />
              <span className="relative grid size-20 place-items-center rounded-full bg-white text-madder shadow-[0_0_0_10px_#ffffff26,0_0_0_21px_#ffffff12]">
                <Icon name="wave" size={40} />
              </span>
            </span>
            <span className="block font-serif text-[2.4rem] leading-[1.08] text-balance sm:text-5xl">
              {prompt}
            </span>
            <span id={description} className="mt-7 block wrap-anywhere">
              <span className="block text-lg leading-snug font-medium text-pretty">{reason}</span>
              <span className="mt-4 block rounded-2xl bg-black/20 px-5 py-4 text-base leading-relaxed text-pretty">
                “{quote}”
              </span>
            </span>
          </span>
        </span>
      </button>
    </dialog>
  );
}
