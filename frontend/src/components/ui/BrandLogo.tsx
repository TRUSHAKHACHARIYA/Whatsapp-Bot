"use client";
import { MessageCircle } from "lucide-react";
import { cn } from "@/lib/utils";

/** The workspace's logo, or the WapiSend mark when it has none. */
export function BrandLogo({ src, name, size = 32 }: { src?: string | null; name?: string; size?: number }) {
  if (src) {
    // A workspace can host its logo anywhere, so next/image (which needs known hosts) does not fit.
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={src} alt={name || "Logo"} style={{ height: size, maxWidth: size * 3 }} className="object-contain flex-shrink-0" />;
  }
  return (
    <div
      style={{ width: size, height: size }}
      className={cn("bg-green-500 flex items-center justify-center flex-shrink-0", size > 40 ? "rounded-xl" : "rounded-lg")}
    >
      <MessageCircle size={size / 2} className="text-white" />
    </div>
  );
}
