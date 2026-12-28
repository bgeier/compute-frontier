import type { Metadata } from 'next';

// The atlas page is a client component, so its title and description live here.
export const metadata: Metadata = {
  title: { absolute: 'Compute Frontier' },   // skip Osiris's "%s | OSIRIS Intelligence" template
  description: 'Map and monitor the AI compute build-out: data centers, construction from orbit, and the money behind them.',
};

export default function AtlasLayout({ children }: { children: React.ReactNode }) {
  return children;
}
