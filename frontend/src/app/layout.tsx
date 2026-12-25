import "./globals.css";
import type { Metadata } from "next";
export const metadata: Metadata = {
  icons: { icon: "/genie.svg" },
  title: "Twiggy Genie • Food delivery",
  description: "Explore menus and order from local kitchens.",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
