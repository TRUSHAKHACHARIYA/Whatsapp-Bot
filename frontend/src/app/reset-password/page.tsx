"use client";

import { Suspense, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { MessageSquare, Loader2, CheckCircle2 } from "lucide-react";
import { toast } from "sonner";

import { authApi } from "@/services/api";
import { getApiErrorMessage } from "@/lib/api-error";

const schema = z
  .object({
    new_password: z.string().min(8, "Password must be at least 8 characters"),
    confirm_password: z.string(),
  })
  .refine((d) => d.new_password === d.confirm_password, {
    message: "Passwords do not match",
    path: ["confirm_password"],
  });

type ResetPasswordForm = z.infer<typeof schema>;

function ResetPasswordForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const token = searchParams.get("token");
  const [loading, setLoading] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<ResetPasswordForm>({ resolver: zodResolver(schema) });

  const onSubmit = async (data: ResetPasswordForm) => {
    if (!token) {
      setError("Missing or invalid reset link. Request a new one.");
      return;
    }
    setLoading(true);
    setError(null);
    try {
      await authApi.confirmPasswordReset(token, data.new_password);
      setDone(true);
      toast.success("Password updated. You can now sign in.");
      setTimeout(() => router.push("/login"), 1500);
    } catch (err: unknown) {
      setError(getApiErrorMessage(err, "This reset link is invalid or has expired."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-gray-50 flex items-center justify-center p-4">
      <div className="w-full max-w-sm">
        <div className="flex flex-col items-center mb-8">
          <div className="w-12 h-12 bg-green-500 rounded-xl flex items-center justify-center mb-3">
            <MessageSquare className="text-white" size={24} />
          </div>
          <h1 className="text-2xl font-semibold text-gray-900">WapiSend</h1>
          <p className="text-sm text-gray-500 mt-1">Set a new password</p>
        </div>

        <div className="bg-white rounded-2xl border border-gray-200 p-6 shadow-sm">
          {!token ? (
            <div className="text-center py-2">
              <p className="text-sm text-gray-700 font-medium mb-1">Invalid reset link</p>
              <p className="text-xs text-gray-500 mb-4">
                This link is missing its token. Request a new password reset.
              </p>
              <a href="/forgot-password" className="text-sm text-green-600 hover:underline font-medium">
                Request new link
              </a>
            </div>
          ) : done ? (
            <div className="text-center py-2">
              <CheckCircle2 className="mx-auto text-green-500 mb-3" size={32} />
              <p className="text-sm text-gray-700 font-medium">Password updated</p>
              <p className="text-xs text-gray-500 mt-1">Redirecting you to sign in...</p>
            </div>
          ) : (
            <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
              <div>
                <label className="block text-sm text-gray-600 mb-1">New Password</label>
                <input
                  {...register("new_password")}
                  type="password"
                  placeholder="Min 8 characters"
                  className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-green-500/30 focus:border-green-400"
                />
                {errors.new_password && (
                  <p className="text-xs text-red-500 mt-1">{errors.new_password.message}</p>
                )}
              </div>

              <div>
                <label className="block text-sm text-gray-600 mb-1">Confirm Password</label>
                <input
                  {...register("confirm_password")}
                  type="password"
                  placeholder="Repeat password"
                  className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-green-500/30 focus:border-green-400"
                />
                {errors.confirm_password && (
                  <p className="text-xs text-red-500 mt-1">{errors.confirm_password.message}</p>
                )}
              </div>

              {error && <p className="text-xs text-red-500">{error}</p>}

              <button
                type="submit"
                disabled={loading}
                className="w-full py-2.5 bg-green-500 hover:bg-green-600 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-60 flex items-center justify-center gap-2"
              >
                {loading && <Loader2 size={14} className="animate-spin" />}
                Update Password
              </button>
            </form>
          )}
        </div>

        <p className="text-center text-sm text-gray-500 mt-4">
          <a href="/login" className="text-green-600 hover:underline font-medium">
            Back to sign in
          </a>
        </p>
      </div>
    </div>
  );
}

export default function ResetPasswordPage() {
  return (
    <Suspense fallback={null}>
      <ResetPasswordForm />
    </Suspense>
  );
}
