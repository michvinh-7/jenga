import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Jenga",
  description: "A research paper as a tower of evidence",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
