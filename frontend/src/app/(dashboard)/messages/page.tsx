import { Suspense } from "react";
import { MessagesInbox } from "@/features/messages/messages-inbox";

export default function Page() {
  // The inbox reads ?contact= to preselect a conversation, and useSearchParams needs a
  // boundary so the rest of the route can still be prerendered.
  return (
    <Suspense>
      <MessagesInbox />
    </Suspense>
  );
}
