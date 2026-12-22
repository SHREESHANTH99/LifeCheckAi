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

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body suppressHydrationWarning className="relative min-h-screen bg-bg-primary text-text-primary antialiased">
        <ClientLayout>{children}</ClientLayout>
        {process.env.VERCEL === "1" && <Analytics />}
      </body>
    </html>
  );
}
