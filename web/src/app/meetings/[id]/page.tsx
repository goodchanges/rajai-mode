import { Suspense } from "react";
import MeetingView from "./meeting-view";

async function Details({ params }: PageProps<"/meetings/[id]">) {
  const { id } = await params;
  return <MeetingView id={id} key={id} />;
}

export default function MeetingPage(props: PageProps<"/meetings/[id]">) {
  return (
    <Suspense fallback={<p className="text-muted">Loading meeting…</p>}>
      <Details {...props} />
    </Suspense>
  );
}
