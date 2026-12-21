import type { Metadata } from 'next';
import './globals.css';
import { Providers } from './providers';
import { ConsentBanner } from '@/components/ui/ConsentBanner';

export const metadata: Metadata = {
  title: {
    default: 'TaxShield Professional — CA Practice, Tally Companion & Compliance OS',
    template: '%s — TaxShield Professional',
  },
  description:
    'Tally Companion & Practice OS for Indian CA firms, tax consultants, and clients. Deterministic GST, TDS, ITR, SA 230 workpapers, and client compliance.',
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL || 'http://localhost:3000'),
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html lang="en">
      <body className="font-sans antialiased">
        <Providers>{children}</Providers>
        <ConsentBanner />
      </body>
    </html>
  );
}