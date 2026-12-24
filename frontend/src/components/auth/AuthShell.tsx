"use client";
import { useEffect, useState } from "react";
import { BrandLogo } from "@/components/ui/BrandLogo";
import { apiClient, MOCK_API } from "@/services/api";
import { applyTheme } from "@/lib/theme";

export interface Branding {
  name: string;
  slug: string;
  logo_url: string | null;
  primary_color: string | null;
}

/** Branding for a workspace's own domain, or for links like /login?workspace=acme. */
export function useBranding(): Branding | null {
  const [branding, setBranding] = useState<Branding | null>(null);

  useEffect(() => {
    let cancelled = false;
    applyTheme(null);
    const slug = new URLSearchParams(window.location.search).get("workspace");
    const host = window.location.hostname;
    const isLocal = !host.includes(".") || /^[\d.]+$/.test(host);
    if (MOCK_API || (!slug && isLocal)) return;
    apiClient
      .get<Branding>("/tenants/branding", { params: slug ? { slug } : { domain: host } })
      .then(({ data }) => {
        if (cancelled) return;
        setBranding(data);
        applyTheme(data.primary_color);
      })
      .catch(() => {}); // not a branded address
    return () => { cancelled = true; };
  }, []);

  return branding;
}

export function AuthShell({
  branding, subtitle, children, footer,
}: {
  branding: Branding | null;
  subtitle: string;
  children: React.ReactNode;
  footer?: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="flex flex-col items-center mb-8">
          <div className="mb-3">
            <BrandLogo src={branding?.logo_url} name={branding?.name} size={48} />
          </div>
          <h1 className="text-2xl font-semibold text-gray-900">{branding?.name || "WapiSend"}</h1>
          <p className="text-sm text-gray-500 mt-1">{subtitle}</p>
        </div>
        <div className="bg-white rounded-2xl border border-gray-200 p-6 shadow-sm">{children}</div>
        {footer}
      </div>
    </div>
  );
}
