"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { MessageSquare, Loader2, CheckCircle2 } from "lucide-react";

import { authApi } from "@/services/api";
import { getApiErrorMessage } from "@/lib/api-error";

const schema = z.object({
  tenant_slug: z.string().min(1, "Company slug is required"),
  email: z.string().email("Enter a valid email"),
});

type ForgotPasswordForm = z.infer<typeof schema>;

export default function ForgotPasswordPage() {
  const [loading, setLoading] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<ForgotPasswordForm>({ resolver: zodResolver(schema) });

  const onSubmit = async (data: ForgotPasswordForm) => {
    setLoading(true);
    setError(null);
    try {
      await authApi.requestPasswordReset(data.email, data.tenant_slug);
      setSent(true);
    } catch (err: unknown) {
      setError(getApiErrorMessage(err, "Something went wrong. Please try again."));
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
          <p className="text-sm text-gray-500 mt-1">Reset your password</p>
        </div>

        <div className="bg-white rounded-2xl border border-gray-200 p-6 shadow-sm">
          {sent ? (
            <div className="text-center py-2">
              <CheckCircle2 className="mx-auto text-green-500 mb-3" size={32} />
              <p className="text-sm text-gray-700 font-medium mb-1">Check your email</p>
              <p className="text-xs text-gray-500">
                If an account exists for that email and workspace, we've sent a password reset link.
              </p>
            </div>
          ) : (
            <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
              <p className="text-sm text-gray-500">
                Enter your workspace slug and email and we'll send you a reset link.
              </p>

              <div>
                <label className="block text-sm text-gray-600 mb-1">Company Slug</label>
                <input
                  {...register("tenant_slug")}
                  placeholder="acme-furniture"
                  className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-green-500/30 focus:border-green-400"
                />
                {errors.tenant_slug && (
                  <p className="text-xs text-red-500 mt-1">{errors.tenant_slug.message}</p>
                )}
              </div>

              <div>
                <label className="block text-sm text-gray-600 mb-1">Email</label>
                <input
                  {...register("email")}
                  type="email"
                  placeholder="you@company.com"
                  className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-green-500/30 focus:border-green-400"
                />
                {errors.email && (
                  <p className="text-xs text-red-500 mt-1">{errors.email.message}</p>
                )}
              </div>

              {error && <p className="text-xs text-red-500">{error}</p>}

              <button
                type="submit"
                disabled={loading}
                className="w-full py-2.5 bg-green-500 hover:bg-green-600 text-white text-sm font-medium rounded-lg transition-colors disabled:opacity-60 flex items-center justify-center gap-2"
              >
                {loading && <Loader2 size={14} className="animate-spin" />}
                Send Reset Link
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
