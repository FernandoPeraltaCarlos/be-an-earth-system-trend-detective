import type { Metadata } from "next";
import "../globals.css";

export const metadata: Metadata = {
  title: "Earth Trend Detective — Precipitation",
  description: "Explore local precipitation observations and exploratory trend statistics.",
};

export default function WorkbenchLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
