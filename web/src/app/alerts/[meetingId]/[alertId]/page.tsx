import { Suspense } from "react";
import AlertView from "./alert-view";

type Props = PageProps<"/alerts/[meetingId]/[alertId]">;

async function MeetingAlert({ params }: Props) {
  const { meetingId, alertId } = await params;
  // Next already encodes page params, including the colons in timestamp IDs.
  const meetingPath = `/api/backend/meetings/${meetingId}`;
  const path = `${meetingPath}/alerts/${alertId}`;
  return <AlertView key={path} path={path} meetingPath={meetingPath} />;
}

export default function AlertPage(props: Props) {
  return (
    <section className="compact-panel">
      <Suspense fallback={<p role="status" className="p-8 text-center text-muted">Loading alert…</p>}>
        <MeetingAlert {...props} />
      </Suspense>
    </section>
  );
}
