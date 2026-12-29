import type { Metadata } from "next";
import type { ReactNode } from "react";

import { Header } from "@/components/header";
import "./globals.css";

export const metadata: Metadata = { title: "ShopLab", description: "A small demo shop." };

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en-IN">
      <body>
        <Header />
        <main>{children}</main>
      </body>
    </html>
  );
}
