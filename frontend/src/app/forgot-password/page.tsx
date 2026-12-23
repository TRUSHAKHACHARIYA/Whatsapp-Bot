"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import { authApi } from "@/services/api";
import { getApiErrorMessage } from "@/lib/api-error";
import { AuthShell, useBranding } from "@/components/auth/AuthShell";
import { Button, Input } from "@/components/ui";

export default function ForgotPasswordPage() {
  const branding = useBranding();
  const [slug, setSlug] = useState("");
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);

  useEffect(() => { if (branding) setSlug(branding.slug); }, [branding]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    try {
      await authApi.requestPasswordReset(email.trim(), slug.trim());
      setSent(true);
    } catch (err) {
      toast.error(getApiErrorMessage(err, "Could not send the reset email."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell
      branding={branding}
      subtitle="Reset your password"
      footer={
        <p className="text-center text-sm mt-4">
          <Link href="/login" className="text-green-600 hover:underline">Back to sign in</Link>
        </p>
      }
    >
      {sent ? (
        <p className="text-sm text-gray-600" role="status">
          If that account exists, a reset link is on its way to <strong>{email}</strong>. It works for one hour.
        </p>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          {!branding && (
            <Input label="Company Slug" value={slug} onChange={(e) => setSlug(e.target.value)} placeholder="acme-furniture" required />
          )}
          <Input label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@company.com" required />
          <Button type="submit" variant="primary" loading={loading} className="w-full justify-center">Email me a link</Button>
        </form>
      )}
    </AuthShell>
  );
}
