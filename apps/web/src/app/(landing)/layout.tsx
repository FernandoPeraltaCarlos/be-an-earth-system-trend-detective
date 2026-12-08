import type { Metadata, Viewport } from "next";
import { DM_Sans } from "next/font/google";
import "./landing.css";

const dmSans = DM_Sans({
  subsets: ["latin"],
  weight: ["400", "500", "700"],
  variable: "--font-dm-sans",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Earth Trends — Explore the past. Understand the planet.",
  description:
    "Discover how rainfall patterns change across the globe. Select a region, explore historical data, and uncover meaningful trends through interactive maps and science-backed insights.",
};

export const viewport: Viewport = {
  themeColor: "#072a66",
};

export default function LandingLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={dmSans.variable}>
      <body>{children}</body>
    </html>
  );
}
