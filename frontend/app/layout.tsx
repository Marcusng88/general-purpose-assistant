import type { Metadata } from "next";
import "@fontsource-variable/syne";
import "@fontsource-variable/outfit";
import "@fontsource-variable/jetbrains-mono";
import "./globals.css";

export const metadata: Metadata = {
  title: "Nexus — General Purpose Assistant",
  description: process.env.NEXT_PUBLIC_PORTFOLIO === "1" ? "On-device writing, chat and scheduling" : "Multi-agent AI with web search, code execution, research & writing",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
