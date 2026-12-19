import Image from "next/image";
import { Tilt } from "./art";

const icons = {
  wave: "M3 10v4m4.5-9v14M12 3v18m4.5-14v10M21 10v4",
  note: "M5 3h10l4 4v14H5zM14 3v5h5M9 12h6m-6 4h5",
  check: "m4 12 5 5 11-11",
  question: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM9 9a3 3 0 1 1 5 2.2c-1.4 1-2 1.3-2 2.8m0 3h.01",
  phone: "M7 3H4a1 1 0 0 0-1 1c0 9 8 17 17 17a1 1 0 0 0 1-1v-3l-5-2-2 2a18 18 0 0 1-7-7l2-2z",
  replay: "M3 4v6h6M3 10a9 9 0 1 1 1 7",
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  calendar: "M5 5h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM7 3v4m10-4v4M3 10h18m-9 3v5m-2.5-2.5h5",
  settings: "M9 5 10 2h4l1 3 2 1 3-.5 2 3.5-2 2v2l2 2-2 3.5-3-.5-2 1-1 3h-4l-1-3-2-1-3 .5L2 15l2-2v-2L2 9l2-3.5 3 .5Z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0Z",
  plus: "M12 5v14M5 12h14",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  right: "m9 6 6 6-6 6",
  bell: "M18 9a6 6 0 0 0-12 0c0 6-2.5 6-2.5 8h17C20.5 15 18 15 18 9M10 20a2.5 2.5 0 0 0 4 0M12 2v1",
  camera: "M9 4h6l2 3h3a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V9a2 2 0 0 1 2-2h3z M16 13a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  video: "M4 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM16 10l6-4v12l-6-4",
  close: "M6 6l12 12M6 18 18 6",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z M12 6v6l4 2",
  link: "m10 13 4-4m-6 1-3 3a4.25 4.25 0 0 0 6 6l3-3m-4-8 3-3a4.25 4.25 0 0 1 6 6l-3 3",
  person: "M16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2",
  spark: "M10 4q1 8 8 9-7 1-8 9-1-8-8-9 7-1 8-9ZM19 2v6M16 5h6",
  upload: "M12 16V3m-5 5 5-5 5 5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4",
};

export function Icon({ name, size = 20 }: { name: keyof typeof icons; size?: number }) {
  return (
    <svg aria-hidden="true" width={size} height={size} viewBox="0 0 24 24"
      fill="none" stroke="currentColor" strokeWidth="1.8"
      strokeLinecap="round" strokeLinejoin="round" className="shrink-0">
      <path d={icons[name]} />
    </svg>
  );
}

export function SelfieCard({ name, url }: { name: string; url: string }) {
  return (
    <Tilt className="rounded-[20px]">
      <figure className="relative aspect-[1.8] w-full overflow-hidden rounded-[20px] bg-night shadow-[0_18px_40px_-22px_#26346b]">
        <Image unoptimized fill src={url} alt={name + "’s photo"} referrerPolicy="no-referrer"
          className="object-cover object-[center_35%]" />
        <figcaption className="absolute inset-x-0 bottom-0 bg-night/85 px-3 py-2 text-center text-xs leading-relaxed wrap-anywhere text-cotton backdrop-blur-sm">
          {name}&apos;s AI notetaker · away, will be alerted if needed
        </figcaption>
      </figure>
    </Tilt>
  );
}
