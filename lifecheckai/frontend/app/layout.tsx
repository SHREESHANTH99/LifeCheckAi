import type { Metadata } from "next";
import { Analytics } from "@vercel/analytics/next";
import { ClientLayout } from "./client-layout";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://life-check-ai.vercel.app"),
  title: "LifeCheck AI — Environmental Safety Intelligence",
  description:
    "Clear, factual air quality, weather, groundwater, and environmental hazard intelligence for Indian cities.",
};

const themeInitScript = `
(function() {
  try {
    var saved = localStorage.getItem("lifecheck_theme");
    var theme = saved === "light" || saved === "dark" ? saved : "dark";
    document.documentElement.dataset.theme = theme;
    document.documentElement.style.colorScheme = theme;
  } catch (e) {
    document.documentElement.dataset.theme = "dark";
  }
})();
`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" data-theme="dark" data-scroll-behavior="smooth" suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeInitScript }} />
      </head>
      <body suppressHydrationWarning className="relative min-h-screen bg-bg-primary text-text-primary antialiased">
        <ClientLayout>{children}</ClientLayout>
        {process.env.VERCEL === "1" && <Analytics />}
      </body>
    </html>
  );
}
