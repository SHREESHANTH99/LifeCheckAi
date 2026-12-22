import type { Metadata } from "next";
import { Analytics } from "@vercel/analytics/next";
import "./globals.css";

export const metadata: Metadata = {
  metadataBase: new URL("https://life-check-ai.vercel.app"),
  title: "LifeCheck AI — Real-time Safety Intelligence",
  description:
    "Real-time air quality, weather safety, pollen levels, and AI-powered health alerts for any city. Stay safe with LifeCheck AI.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body suppressHydrationWarning className="relative min-h-screen">
        <ClientLayout>{children}</ClientLayout>
        {process.env.VERCEL === "1" && <Analytics />}
      </body>
    </html>
  );
}

// Client layout wrapper (separate component for "use client" boundary)
import { ClientLayout } from "./client-layout";
