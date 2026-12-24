"use client";

import { useQuery } from "@tanstack/react-query";
import {
  MessageCircle, UserPlus, TrendingUp, Megaphone,
  ArrowUpRight, ArrowDownRight, Bot, Users
} from "lucide-react";
import Link from "next/link";
import { analyticsApi, chatApi, MOCK_API } from "@/services/api";
import { Avatar, Spinner } from "@/components/ui";
import { formatTime } from "@/lib/utils";
import { useTenant } from "@/hooks/useTenant";
import { useAuthStore } from "@/store/auth.store";
import AppLayout, { Topbar } from "@/components/layout/AppLayout";

interface StatCardProps {
  label: string;
  value: string | number;
  delta?: string;
  trend?: "up" | "down" | "neutral";
  icon: React.ReactNode;
}

function StatCard({ label, value, delta, trend, icon }: StatCardProps) {
  return (
    <div className="bg-white rounded-xl border border-gray-100 p-5">
      <div className="flex items-center justify-between mb-3">
        <span className="text-xs text-gray-500">{label}</span>
        <span className="text-gray-400">{icon}</span>
      </div>
      <div className="text-2xl font-semibold text-gray-900">{value}</div>
      {delta && (
        <div className={`flex items-center gap-1 mt-1 text-xs ${
          trend === "up" ? "text-green-600" : trend === "down" ? "text-red-500" : "text-gray-400"
        }`}>
          {trend === "up" && <ArrowUpRight size={12} />}
          {trend === "down" && <ArrowDownRight size={12} />}
          {delta}
        </div>
      )}
    </div>
  );
}

export default function DashboardPage() {
  const { user } = useAuthStore();
  const { data: tenant } = useTenant();

  const { data: stats, isLoading } = useQuery({
    queryKey: ["analytics-dashboard"],
    queryFn: () => analyticsApi.dashboard(30).then((r) => r.data),
    refetchInterval: 60_000,
  });

  if (isLoading) {
    return (
      <AppLayout>
        <Topbar title="Dashboard" />
        <div className="p-6 grid grid-cols-4 gap-4">
          {[...Array(4)].map((_, i) => (
            <div key={i} className="bg-white rounded-xl border border-gray-100 p-5 animate-pulse h-28" />
          ))}
        </div>
      </AppLayout>
    );
  }

  return (
    <AppLayout>
    <Topbar title="Dashboard" />
    <div className="flex-1 overflow-y-auto p-6 space-y-6">
      {/* Greeting */}
      <div>
        <h1 className="text-lg font-semibold text-gray-900">
          {greeting()}, {user?.name?.split(" ")[0]} 👋
        </h1>
        <p className="text-sm text-gray-500 mt-0.5">
          Here is what happened at {tenant?.name || user?.tenant_name} in the last 30 days.
        </p>
      </div>

      {/* Stats grid */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Total Messages"
          value={stats?.messages?.total?.toLocaleString() ?? "—"}
          {...change(stats?.messages?.total, stats?.previous?.messages)}
          icon={<MessageCircle size={16} />}
        />
        <StatCard
          label="New Leads"
          value={stats?.leads?.new ?? "—"}
          {...change(stats?.leads?.new, stats?.previous?.leads)}
          icon={<UserPlus size={16} />}
        />
        <StatCard
          label="Conversion Rate"
          value={`${stats?.leads?.conversion_rate || 0}%`}
          {...pointsChange(stats?.leads?.conversion_rate, stats?.previous?.conversion_rate)}
          icon={<TrendingUp size={16} />}
        />
        <StatCard
          label="Active Campaigns"
          value={stats?.campaigns?.active || 0}
          delta={
            stats?.campaigns?.scheduled !== undefined
              ? `${stats.campaigns.scheduled} scheduled · ${stats.campaigns.running} live`
              : undefined
          }
          trend="neutral"
          icon={<Megaphone size={16} />}
        />
      </div>

      {/* Two column: recent conversations + pipeline */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="lg:col-span-2 bg-white rounded-xl border border-gray-100 p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-medium text-gray-900">Recent Conversations</h2>
            <Link href="/inbox" className="text-xs text-green-600 hover:underline">
              View all →
            </Link>
          </div>
          <ConversationList />
        </div>

        <div className="bg-white rounded-xl border border-gray-100 p-5">
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-sm font-medium text-gray-900">Automation Overview</h2>
          </div>
          <div className="space-y-4">
            <div>
              <div className="flex items-center gap-2 mb-1">
                <Bot size={14} className="text-green-500" />
                <span className="text-xs text-gray-600">Bot Handled</span>
                <span className="ml-auto text-xs font-medium">
                  {stats?.conversations?.bot_handled || 0}
                </span>
              </div>
              <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
                <div
                  className="h-full bg-green-400 rounded-full transition-all"
                  style={{ width: `${stats?.conversations?.automation_rate || 0}%` }}
                />
              </div>
            </div>
            <div>
              <div className="flex items-center gap-2 mb-1">
                <Users size={14} className="text-blue-500" />
                <span className="text-xs text-gray-600">Agent Handled</span>
                <span className="ml-auto text-xs font-medium">
                  {stats?.conversations?.agent_handled || 0}
                </span>
              </div>
              <div className="h-1.5 bg-gray-100 rounded-full overflow-hidden">
                <div
                  className="h-full bg-blue-400 rounded-full transition-all"
                  style={{
                    width: `${stats?.conversations?.agent_handled ? 100 - stats.conversations.automation_rate : 0}%`,
                  }}
                />
              </div>
            </div>
            <div className="pt-2 border-t border-gray-100">
              <div className="text-2xl font-semibold text-gray-900">
                {stats?.conversations?.automation_rate || 0}%
              </div>
              <div className="text-xs text-gray-500">automation rate</div>
            </div>
          </div>
        </div>
      </div>
    </div>
    </AppLayout>
  );
}

interface RecentConversation {
  id: string;
  unread_count: number;
  last_message_at: string | null;
  last_message_preview: string | null;
  contact: { name: string | null; phone: string };
}

function ConversationList() {
  const { data: conversations = [], isLoading } = useQuery<RecentConversation[]>({
    queryKey: ["conversations", "recent"],
    queryFn: () => chatApi.conversations({ limit: 5 }).then((r) => r.data),
    refetchInterval: 30_000,
    enabled: !MOCK_API,
  });

  if (isLoading) return <div className="flex justify-center py-8"><Spinner /></div>;
  if (conversations.length === 0) {
    return <p className="text-sm text-gray-400 py-6 text-center">No conversations yet. They appear here when customers message you.</p>;
  }
  return (
    <div className="space-y-1">
      {conversations.map((c) => {
        const name = c.contact.name || c.contact.phone;
        return (
          <Link
            key={c.id}
            href={`/inbox?conversation=${c.id}`}
            className="flex items-center gap-3 px-3 py-2.5 rounded-lg hover:bg-gray-50 transition-colors"
          >
            <Avatar name={name} />
            <div className="flex-1 min-w-0">
              <div className="text-sm font-medium text-gray-900">{name}</div>
              <div className="text-xs text-gray-400 truncate">{c.last_message_preview}</div>
            </div>
            <div className="text-right flex-shrink-0">
              <div className="text-xs text-gray-400">{c.last_message_at && formatTime(c.last_message_at)}</div>
              {c.unread_count > 0 && (
                <div className="min-w-4 h-4 px-1 bg-green-500 text-white text-[9px] rounded-full inline-flex items-center justify-center mt-0.5">
                  {c.unread_count > 9 ? "9+" : c.unread_count}
                </div>
              )}
            </div>
          </Link>
        );
      })}
    </div>
  );
}

function greeting(): string {
  const hour = new Date().getHours();
  return hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

/** Change against the 30 days before. Empty when there is nothing to compare with. */
function change(current = 0, previous?: number): Pick<StatCardProps, "delta" | "trend"> {
  if (!previous) return {};
  const percent = Math.round(((current - previous) / previous) * 100);
  return {
    delta: `${percent > 0 ? "+" : ""}${percent}% vs previous 30 days`,
    trend: percent > 0 ? "up" : percent < 0 ? "down" : "neutral",
  };
}

function pointsChange(current = 0, previous?: number): Pick<StatCardProps, "delta" | "trend"> {
  if (previous === undefined) return {};
  const points = Math.round((current - previous) * 10) / 10;
  return {
    delta: `${points > 0 ? "+" : ""}${points} points vs previous 30 days`,
    trend: points > 0 ? "up" : points < 0 ? "down" : "neutral",
  };
}
