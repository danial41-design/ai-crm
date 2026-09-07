import type { Metadata } from "next";
import { Inter } from "next/font/google";
import Script from "next/script";
import "./globals.css";

// Variable axis: two files instead of eight, and every weight the landing
// asks for (including 550 and 650) is a real instance rather than a synthesis.
const inter = Inter({
  subsets: ["latin", "cyrillic"],
  display: "swap",
  variable: "--font-inter",
});

export const metadata: Metadata = {
  // Absolute URLs for the OG card. Deploys set the real origin; the fallback
  // only has to keep the build from guessing.
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000"),
  title: "IFlowCRM — универсальная AI-first CRM",
  description:
    "IFlowCRM ведёт диалоги, квалифицирует лиды, использует знания компании и управляет сделками — от первого сообщения до результата.",
  openGraph: {
    title: "IFlowCRM — универсальная AI-first CRM",
    description:
      "AI — не чат-бот сбоку, а операционный слой всей системы: диалоги, знания, лиды, сделки и задачи в одном потоке.",
    images: ["/iflow/og.jpg"],
    type: "website",
  },
};

/**
 * Stamps the saved workspace theme before first paint so the sidebar never
 * flashes light on a dark workspace. Only the attribute is set here: the
 * matching `color-scheme` is scoped to `.workspace` in globals.css, which
 * keeps the public pages light whatever the operator picked.
 *
 * The same pass decides whether the landing may animate. `iflow-motion` is the
 * switch every reveal reads: without it the marketing page renders in its
 * final state, which is what a no-JS or reduced-motion visitor gets.
 */
const bootstrap = `
(()=>{try{const t=localStorage.getItem("onaicode_theme");
document.documentElement.dataset.theme=t==="light"?"light":"dark"}
catch(_){document.documentElement.dataset.theme="dark"}
try{if(!matchMedia("(prefers-reduced-motion: reduce)").matches)
document.documentElement.classList.add("iflow-motion")}catch(_){}})()`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ru" className={inter.variable} suppressHydrationWarning>
      <head>
        <Script id="workspace-bootstrap" strategy="beforeInteractive">
          {bootstrap}
        </Script>
      </head>
      <body>{children}</body>
    </html>
  );
}
