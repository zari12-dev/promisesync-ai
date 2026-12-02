import type { Metadata } from "next";
import { Inter, Libre_Caslon_Text } from "next/font/google";
import { AuthProvider } from "@/components/AuthProvider";
import { Chrome } from "@/components/Chrome";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-inter",
});

const caslon = Libre_Caslon_Text({
  subsets: ["latin"],
  weight: ["400", "700"],
  display: "swap",
  variable: "--font-caslon",
});

export const metadata: Metadata = {
  title: "PromiseSync AI — invoice review",
  description:
    "Checks each supplier invoice against the purchase order and the deals agreed on calls. Unclear invoices go to a person, and every decision is recorded.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${inter.variable} ${caslon.variable}`}>
      <body>
        <AuthProvider>
          <Chrome>{children}</Chrome>
        </AuthProvider>
      </body>
    </html>
  );
}
