import type { Metadata, Viewport } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Vencatalyst | Sistema Corporativo de Control de Combustible",
  description:
    "Plataforma empresarial Vencatalyst para el control de inventario de gasoil, registro de cargas y despachos, y auditoría de evidencias.",
  manifest: "/manifest.json",
};

export const viewport: Viewport = {
  themeColor: "#E31B23",
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="es">
      <body className="min-h-screen bg-[#f4f6f9] text-slate-800 antialiased">
        {children}
      </body>
    </html>
  );
}
