import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "onAIcode — AI-first CRM",
  description: "Universal CRM that adapts to your business.",
};

/**
 * Stamps the saved workspace theme before first paint so the sidebar never
 * flashes light on a dark workspace. Only the attribute is set here: the
 * matching `color-scheme` is scoped to `.workspace` in globals.css, which
 * keeps the public pages light whatever the operator picked.
 */
const themeBootstrap = `
(()=>{try{const t=localStorage.getItem("onaicode_theme");
document.documentElement.dataset.theme=t==="light"?"light":"dark"}
catch(_){document.documentElement.dataset.theme="dark"}})()`;

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return (
    <html lang="ru" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeBootstrap }} />
      </head>
      <body>{children}</body>
    </html>
  );
}
