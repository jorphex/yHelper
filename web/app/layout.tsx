import "./globals-editorial.css";
import "./globals-editorial-viz.css";
import "./globals-fixes.css";
import "./globals-ylockers.css";
import "./globals-flex.css";
import "./globals-product.css";
import "./globals-vault.css";
import type { Metadata, Viewport } from "next";
import { ReactNode, Suspense } from "react";
import { Sidebar } from "./components/sidebar";
import { Footer } from "./components/footer";
import { ChunkRecovery } from "./components/chunk-recovery";
import { PageTransition } from "./components/page-transition";
import { Providers } from "./providers";

const SOCIAL_IMAGE_VERSION = process.env.NEXT_PUBLIC_SOCIAL_IMAGE_VERSION || "2026-09-05-products";
const siteUrlRaw = process.env.NEXT_PUBLIC_SITE_URL || "https://yhelper.app";
const siteUrl = siteUrlRaw.startsWith("http://") || siteUrlRaw.startsWith("https://") ? siteUrlRaw : `https://${siteUrlRaw}`;
const OPEN_GRAPH_IMAGE_URL = `${siteUrl}/opengraph-image?v=${SOCIAL_IMAGE_VERSION}`;
const TWITTER_IMAGE_URL = `${siteUrl}/twitter-image?v=${SOCIAL_IMAGE_VERSION}`;

export const metadata: Metadata = {
  metadataBase: new URL(siteUrl),
  title: {
    default: "yHelper",
    template: "%s · yHelper",
  },
  description: "Understand Yearn staking rewards, Flex lending, and vault activity. Explore the details when you need them.",
  icons: {
    icon: [
      { url: "/icon.svg", type: "image/svg+xml" },
      { url: "/favicon.ico", sizes: "64x64" },
    ],
    shortcut: ["/favicon.ico"],
    apple: [{ url: "/apple-icon.png", sizes: "180x180", type: "image/png" }],
  },
  openGraph: {
    type: "website",
    url: siteUrl,
    siteName: "yHelper",
    title: "yHelper",
    description: "Understand Yearn staking rewards, Flex lending, and vault activity. Explore the details when you need them.",
    images: [
      {
        url: OPEN_GRAPH_IMAGE_URL,
        width: 1200,
        height: 630,
        alt: "yHelper live Yearn market preview",
      },
    ],
  },
  twitter: {
    card: "summary_large_image",
    title: "yHelper",
    description: "Understand Yearn staking rewards, Flex lending, and vault activity. Explore the details when you need them.",
    images: [TWITTER_IMAGE_URL],
  },
};

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#0a0a0a",
};

// Film grain overlay (ambient radial gradients are on body::before)
function NoiseOverlay() {
  return <div className="noise-overlay" aria-hidden="true" />;
}

export default function RootLayout({ children }: { children: ReactNode }) {
  return (
    <html lang="en">
      <body>
        <NoiseOverlay />
        <ChunkRecovery />
        <a className="skip-link" href="#main-content">
          Skip to main content
        </a>
        
        <Providers>
          <div className="app-shell">
            <Sidebar />

            <main id="main-content" className="main-content" tabIndex={-1}>
              <div className="content-area">
                <Suspense fallback={null}>
                  <PageTransition>
                    {children}
                  </PageTransition>
                </Suspense>
              </div>
              <Footer />
            </main>
          </div>
        </Providers>
      </body>
    </html>
  );
}
