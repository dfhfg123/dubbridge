import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "./globals.css";

const inter = Inter({
  subsets: ["latin"],
  variable: "--font-inter",
  display: "swap",
});

export const metadata: Metadata = {
  title: "dubbridge — 让视频说你的语言",
  description:
    "AI 驱动的跨语配音工具。将英文教学视频自动翻译并时序对齐配音为中文，输出配音 mp4 与双语字幕。",
  keywords: ["视频配音", "AI翻译", "中文配音", "YouTube配音", "跨语配音"],
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh" className={inter.variable}>
      <body className="min-h-full flex flex-col antialiased">
        {children}
      </body>
    </html>
  );
}
