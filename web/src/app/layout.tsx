import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "ChartSpec — Certified Clinical Cohort & ICU Analytics",
  description:
    "Provenance-first 3-Pane Clinical Verification Workspace powered by NVIDIA Auto Ontology.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen antialiased">{children}</body>
    </html>
  );
}
