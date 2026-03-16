import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "General Purpose Assistant",
  description: "AI assistant powered by Gemini + Deep Agents",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
