"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { toast } from "sonner";
import { authApi } from "@/services/api";
import { getApiErrorMessage } from "@/lib/api-error";
import { AuthShell, useBranding } from "@/components/auth/AuthShell";
import { Button, Input } from "@/components/ui";

export default function ResetPasswordPage() {
  const router = useRouter();
  const branding = useBranding();
  const [token, setToken] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setToken(new URLSearchParams(window.location.search).get("token") || "");
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password.length < 8) { toast.error("Password must be at least 8 characters."); return; }
    if (password !== confirm) { toast.error("Passwords do not match."); return; }
    setLoading(true);
    try {
      await authApi.confirmPasswordReset(token!, password);
      toast.success("Password changed. Sign in with your new password.");
      router.push("/login");
    } catch (err) {
      toast.error(getApiErrorMessage(err, "Could not reset the password."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthShell branding={branding} subtitle="Choose a new password">
      {token === "" ? (
        <p className="text-sm text-gray-600">
          This link is incomplete.{" "}
          <Link href="/forgot-password" className="text-green-600 hover:underline">Request a new one</Link>.
        </p>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          <Input label="New Password" type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Min 8 characters" required />
          <Input label="Confirm New Password" type="password" autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} required />
          <Button type="submit" variant="primary" loading={loading} disabled={!token} className="w-full justify-center">Change Password</Button>
        </form>
      )}
    </AuthShell>
  );
}
