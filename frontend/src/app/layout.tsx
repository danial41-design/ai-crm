import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";
import "./auth-flow.css";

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

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ru" className={inter.variable} suppressHydrationWarning>
      <body>{children}</body>
    </html>
  );
}
