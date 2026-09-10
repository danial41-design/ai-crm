import { Suspense } from "react";
import { AccessScreen } from "@/features/access/access-screen";

/** `useSearchParams` needs a Suspense boundary to prerender as a static route. */
export default function Page() {
  return (
    <Suspense fallback={null}>
      <AccessScreen />
    </Suspense>
  );
}
