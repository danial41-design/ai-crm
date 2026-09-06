"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { getToken } from "@/lib/api";
import { LandingPage } from "@/components/landing/LandingPage";

export default function Landing() {
  const router = useRouter();

  // An authenticated operator lands in the workspace, not the pitch.
  useEffect(() => {
    if (getToken()) router.replace("/clients");
  }, [router]);

  return <LandingPage />;
}
