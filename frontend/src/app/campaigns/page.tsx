"use client";

import { useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Megaphone, Plus, Send, Trash2, Clock, CheckCircle, PauseCircle } from "lucide-react";
import { apiClient, AudienceFilter, campaignsApi, contactsApi } from "@/services/api";
import { Button, Input, Modal, EmptyState, Card, Select, Spinner } from "@/components/ui";
import { cn, STATUS_STYLES, formatRelative } from "@/lib/utils";
import { getApiErrorMessage } from "@/lib/api-error";
import { toast } from "sonner";
import AppLayout, { Topbar } from "@/components/layout/AppLayout";

const STATUS_ICONS: Record<string, React.ReactNode> = {
  draft: <PauseCircle size={13} className="text-gray-400" />,
  scheduled: <Clock size={13} className="text-amber-500" />,
  running: <Send size={13} className="text-green-500" />,
  completed: <CheckCircle size={13} className="text-blue-500" />,
  paused: <PauseCircle size={13} className="text-red-400" />,
};

interface Campaign {
  id: string;
  name: string;
  template_name: string;
  template_language: string;
  template_variables: string[];
  audience_filter: Partial<AudienceFilter> | null;
  status: string;
  audience_count: number;
  sent_count: number;
  delivered_count: number;
  read_count: number;
  failed_count: number;
  scheduled_at?: string;
  created_at: string;
}

export default function CampaignsPage() {
  const qc = useQueryClient();
  const [tab, setTab] = useState("all");
  const [createOpen, setCreateOpen] = useState(false);
  const [selectedCampaign, setSelectedCampaign] = useState<Campaign | null>(null);

  const { data: campaigns = [], isLoading } = useQuery({
    queryKey: ["campaigns", tab],
    queryFn: () => campaignsApi.list(tab === "all" ? undefined : tab).then((r) => r.data),
    refetchInterval: 15000,
  });

  const sendMutation = useMutation({
    mutationFn: (id: string) => campaignsApi.send(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["campaigns"] });
      toast.success("Campaign queued for sending.");
    },
    onError: (err: unknown) => toast.error(getApiErrorMessage(err, "Failed to start campaign.")),
  });

  const confirmSend = (c: Campaign) => {
    if (window.confirm(c.status === "paused" ? `Continue sending "${c.name}"?` : `Send "${c.name}" now? This cannot be undone.`)) {
      sendMutation.mutate(c.id);
      setSelectedCampaign(null);
    }
  };

  const unscheduleMutation = useMutation({
    mutationFn: (id: string) => campaignsApi.unschedule(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["campaigns"] });
      setSelectedCampaign(null);
      toast.success("Moved back to drafts.");
    },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to unschedule.")),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => campaignsApi.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["campaigns"] });
      setSelectedCampaign(null);
      toast.success("Campaign deleted.");
    },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to delete campaign.")),
  });

  const totalSent = campaigns.reduce((a: number, c: Campaign) => a + c.sent_count, 0);
  const readRate = (c: Campaign) =>
    c.sent_count > 0 ? Math.round((c.read_count / c.sent_count) * 100) : 0;

  const deliveryRate = (c: Campaign) =>
    c.sent_count > 0 ? Math.round((c.delivered_count / c.sent_count) * 100) : 0;

  return (
    <AppLayout>
      <Topbar
        title="Campaigns"
        actions={
          <Button variant="primary" size="sm" icon={<Plus size={13} />} onClick={() => setCreateOpen(true)}>
            New Campaign
          </Button>
        }
      />

      <div className="flex-1 overflow-y-auto p-6">
        {/* Summary stats */}
        <div className="grid grid-cols-4 gap-3 mb-6">
          {[
            { label: "Total Campaigns", value: campaigns.length },
            { label: "Messages Sent", value: totalSent.toLocaleString() },
            { label: "Read Rate", value: totalSent ? `${Math.round((campaigns.reduce((a: number, c: Campaign) => a + c.read_count, 0) / totalSent) * 100)}%` : "—" },
            { label: "Active Now", value: campaigns.filter((c: Campaign) => c.status === "running").length },
          ].map(({ label, value }) => (
            <div key={label} className="bg-white rounded-xl border border-gray-100 p-4">
              <div className="text-xs text-gray-500 mb-1">{label}</div>
              <div className="text-2xl font-semibold text-gray-900">{value}</div>
            </div>
          ))}
        </div>

        {/* Tabs */}
        <div className="flex gap-1 mb-4 border-b border-gray-100">
          {["all", "running", "scheduled", "draft", "paused", "completed"].map((t) => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={cn(
                "px-4 py-2 text-sm font-medium transition-colors border-b-2 -mb-px",
                tab === t ? "text-green-700 border-green-500" : "text-gray-500 border-transparent hover:text-gray-700"
              )}
            >
              {t.charAt(0).toUpperCase() + t.slice(1)}
            </button>
          ))}
        </div>

        {/* Table */}
        <Card>
          {isLoading ? (
            <div className="flex justify-center py-12"><Spinner /></div>
          ) : campaigns.length === 0 ? (
            <EmptyState
              icon={<Megaphone size={36} />}
              title="No campaigns yet"
              description="Create a broadcast campaign to send WhatsApp messages to your audience."
              action={<Button variant="primary" size="sm" icon={<Plus size={13} />} onClick={() => setCreateOpen(true)}>New Campaign</Button>}
            />
          ) : (
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-100">
                  {["Campaign", "Template", "Audience", "Sent", "Delivered", "Read Rate", "Status", "Date", ""].map((h) => (
                    <th key={h} className="text-left text-xs text-gray-400 font-medium px-4 py-3">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {campaigns.map((c: Campaign) => (
                  <tr key={c.id} className="border-b border-gray-50 hover:bg-gray-50 transition-colors">
                    <td className="px-4 py-3">
                      <button
                        onClick={() => setSelectedCampaign(c)}
                        className="text-sm font-medium text-gray-900 hover:text-green-700 text-left"
                      >
                        {c.name}
                      </button>
                    </td>
                    <td className="px-4 py-3 text-xs text-gray-500 font-mono">{c.template_name}</td>
                    <td className="px-4 py-3 text-sm text-gray-600">{c.audience_count || "—"}</td>
                    <td className="px-4 py-3 text-sm text-gray-600">{c.sent_count || "—"}</td>
                    <td className="px-4 py-3 text-sm text-gray-600">
                      {c.delivered_count > 0 ? `${deliveryRate(c)}%` : "—"}
                    </td>
                    <td className="px-4 py-3">
                      {c.sent_count > 0 ? (
                        <div className="flex items-center gap-2">
                          <div className="w-16 h-1.5 bg-gray-100 rounded-full overflow-hidden">
                            <div className="h-full bg-green-400 rounded-full" style={{ width: `${readRate(c)}%` }} />
                          </div>
                          <span className="text-xs text-gray-600">{readRate(c)}%</span>
                        </div>
                      ) : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1.5">
                        {STATUS_ICONS[c.status]}
                        <span className={cn("text-xs font-medium px-2 py-0.5 rounded-full capitalize", STATUS_STYLES[c.status])}>
                          {c.status}
                        </span>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs text-gray-400">
                      {c.status === "scheduled" && c.scheduled_at ? `Sends ${formatRelative(c.scheduled_at)}` : formatRelative(c.created_at)}
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-1">
                        {["draft", "paused"].includes(c.status) && (
                          <Button
                            size="sm"
                            variant="primary"
                            icon={<Send size={11} />}
                            loading={sendMutation.isPending && sendMutation.variables === c.id}
                            onClick={() => confirmSend(c)}
                          >
                            {c.status === "paused" ? "Resume" : "Send"}
                          </Button>
                        )}
                        {c.status === "draft" && (
                          <button
                            aria-label={`Delete ${c.name}`}
                            onClick={() => { if (window.confirm(`Delete "${c.name}"?`)) deleteMutation.mutate(c.id); }}
                            className="p-1.5 rounded text-gray-400 hover:text-red-500 transition-colors"
                          >
                            <Trash2 size={13} />
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>

      {createOpen && <CreateCampaignModal
        onClose={() => setCreateOpen(false)}
        onCreated={() => { setCreateOpen(false); qc.invalidateQueries({ queryKey: ["campaigns"] }); }}
      />}

      {selectedCampaign && (
        <CampaignDetailModal
          campaign={selectedCampaign}
          open={!!selectedCampaign}
          onClose={() => setSelectedCampaign(null)}
          onSend={() => confirmSend(selectedCampaign)}
          onUnschedule={() => unscheduleMutation.mutate(selectedCampaign.id)}
          onDelete={() => { if (window.confirm(`Delete "${selectedCampaign.name}"?`)) deleteMutation.mutate(selectedCampaign.id); }}
        />
      )}
    </AppLayout>
  );
}

const LANGUAGES = [
  { value: "en", label: "English" },
  { value: "en_US", label: "English (US)" },
  { value: "hi", label: "Hindi" },
  { value: "mr", label: "Marathi" },
  { value: "gu", label: "Gujarati" },
  { value: "ta", label: "Tamil" },
  { value: "te", label: "Telugu" },
];
const STAGES = ["new", "qualified", "contacted", "won", "lost"];

interface Template {
  id: string;
  name: string;
  status: string;
  language: string;
  components: { type: string; text?: string }[];
}

const templateBody = (t?: Template) => t?.components.find((c) => c.type === "BODY")?.text || "";

/** How many {{1}}, {{2}}… a template body has. */
const countVariables = (body: string) =>
  Math.max(0, ...Array.from(body.matchAll(/\{\{(\d+)\}\}/g), (m) => Number(m[1])));

function describeAudience(filter: Partial<AudienceFilter> | null): string {
  const parts = [...(filter?.tags || []), ...(filter?.lead_stages || []).map((s) => `${s} leads`)];
  return parts.length ? parts.join(", ") : "All contacts";
}

function CreateCampaignModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [manual, setManual] = useState({ name: "", language: "en", variables: "" });
  const [variables, setVariables] = useState<string[]>([]);
  const [filter, setFilter] = useState<AudienceFilter>({ tags: [], lead_stages: [] });
  const [scheduledAt, setScheduledAt] = useState("");

  const { data: templates, isLoading: loadingTemplates } = useQuery<Template[]>({
    queryKey: ["templates", "approved"],
    queryFn: () =>
      apiClient.get("/templates/").then((r) => r.data.templates.filter((t: Template) => t.status === "APPROVED")),
    retry: false,
  });
  const { data: tags = [] } = useQuery({
    queryKey: ["contact-tags"],
    queryFn: () => contactsApi.tags().then((r) => r.data),
  });
  const { data: audience } = useQuery({
    queryKey: ["audience-preview", filter],
    queryFn: () => campaignsApi.previewAudience(filter).then((r) => r.data.count),
  });

  const template = templates?.find((t) => t.id === templateId);
  // Without a list from Meta, the template can still be typed in by hand.
  const byHand = !loadingTemplates && !templates?.length;

  const toggle = (key: keyof AudienceFilter, value: string) =>
    setFilter((f) => ({ ...f, [key]: f[key].includes(value) ? f[key].filter((v) => v !== value) : [...f[key], value] }));

  const create = useMutation({
    mutationFn: () =>
      campaignsApi.create({
        name: name.trim(),
        template_name: byHand ? manual.name.trim() : template!.name,
        template_language: byHand ? manual.language : template!.language,
        template_variables: byHand
          ? manual.variables.split("\n").map((v) => v.trim()).filter(Boolean)
          : variables,
        audience_filter: filter,
        // The input gives local time without a zone; the API needs to know which
        scheduled_at: scheduledAt ? new Date(scheduledAt).toISOString() : undefined,
      }),
    onSuccess: () => {
      toast.success(scheduledAt ? "Campaign scheduled." : "Campaign saved as a draft.");
      onCreated();
    },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to create campaign.")),
  });

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!byHand && !template) { toast.error("Choose a template."); return; }
    if (!byHand && variables.some((v) => !v.trim())) { toast.error("Fill in every template variable."); return; }
    create.mutate();
  };

  return (
    <Modal open onClose={onClose} title="New Campaign" width="max-w-lg">
      <form onSubmit={submit} className="space-y-4">
        <Input label="Campaign Name" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Summer Sale" required />

        {loadingTemplates ? (
          <Spinner />
        ) : byHand ? (
          <>
            <p className="text-xs text-gray-500">
              No approved templates could be loaded from Meta. You can enter one by name; it must match exactly.
            </p>
            <div className="grid grid-cols-2 gap-3">
              <Input label="Template Name" value={manual.name} onChange={(e) => setManual({ ...manual, name: e.target.value })} placeholder="promo_summer_v2" required />
              <Select label="Template Language" value={manual.language} onChange={(e) => setManual({ ...manual, language: e.target.value })} options={LANGUAGES} />
            </div>
            <div>
              <label htmlFor="manual-variables" className="block text-xs text-gray-500 mb-1">Variables, one per line</label>
              <textarea
                id="manual-variables"
                rows={2}
                value={manual.variables}
                onChange={(e) => setManual({ ...manual, variables: e.target.value })}
                placeholder="{{name}}"
                className="w-full px-3 py-2 text-sm border border-gray-200 rounded-lg font-mono focus:outline-none focus:ring-2 focus:ring-green-500/20"
              />
            </div>
          </>
        ) : (
          <>
            <Select
              label="Template"
              value={templateId}
              onChange={(e) => {
                setTemplateId(e.target.value);
                const next = templates?.find((t) => t.id === e.target.value);
                setVariables(Array(countVariables(templateBody(next))).fill("").map((_, i) => (i === 0 ? "{{name}}" : "")));
              }}
              options={[
                { value: "", label: "Choose an approved template…" },
                ...(templates || []).map((t) => ({ value: t.id, label: `${t.name} (${t.language})` })),
              ]}
            />
            {template && (
              <div className="bg-gray-50 rounded-lg p-3 text-sm text-gray-700 whitespace-pre-wrap">{templateBody(template)}</div>
            )}
            {variables.map((value, i) => (
              <Input
                key={i}
                label={`Variable {{${i + 1}}}`}
                value={value}
                onChange={(e) => setVariables(variables.map((v, k) => (k === i ? e.target.value : v)))}
              />
            ))}
          </>
        )}
        {(byHand || variables.length > 0) && (
          <p className="text-xs text-gray-400">
            {"{{name}}, {{phone}} and {{city}} are filled in for each contact."}
          </p>
        )}

        <fieldset>
          <legend className="text-xs text-gray-500 mb-1.5">Audience</legend>
          <div className="flex flex-wrap gap-1.5">
            {tags.map((t) => (
              <Chip key={t} active={filter.tags.includes(t)} onClick={() => toggle("tags", t)}>{t}</Chip>
            ))}
            {STAGES.map((s) => (
              <Chip key={s} active={filter.lead_stages.includes(s)} onClick={() => toggle("lead_stages", s)}>{`Lead: ${s}`}</Chip>
            ))}
          </div>
          <p className="text-xs text-gray-500 mt-2">
            {audience === undefined ? "Counting…" : <><strong>{audience.toLocaleString()}</strong> contacts will receive this.</>}{" "}
            <span className="text-gray-400">
              Nothing selected means everyone. With several tags, a contact needs all of them. Opted-out contacts are always skipped.
            </span>
          </p>
        </fieldset>

        <div>
          <Input label="Schedule (optional)" type="datetime-local" value={scheduledAt} onChange={(e) => setScheduledAt(e.target.value)} />
          <p className="text-xs text-gray-400 mt-1">Your local time. Leave empty to save as a draft.</p>
        </div>

        <div className="flex justify-end gap-2 pt-2 border-t border-gray-100">
          <Button type="button" size="sm" onClick={onClose}>Cancel</Button>
          <Button type="submit" size="sm" variant="primary" loading={create.isPending}>
            {scheduledAt ? "Schedule Campaign" : "Save Draft"}
          </Button>
        </div>
      </form>
    </Modal>
  );
}

function Chip({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "text-xs px-2.5 py-1 rounded-full border transition-colors",
        active ? "bg-green-50 border-green-400 text-green-700" : "border-gray-200 text-gray-600 hover:border-gray-300"
      )}
    >
      {children}
    </button>
  );
}

function CampaignDetailModal({
  campaign, open, onClose, onSend, onUnschedule, onDelete,
}: {
  campaign: Campaign;
  open: boolean;
  onClose: () => void;
  onSend: () => void;
  onUnschedule: () => void;
  onDelete: () => void;
}) {
  const readRate = campaign.sent_count > 0 ? Math.round((campaign.read_count / campaign.sent_count) * 100) : 0;

  return (
    <Modal open={open} onClose={onClose} title={campaign.name} width="max-w-lg">
      <div className="space-y-4">
        <div className="flex items-center gap-2">
          {STATUS_ICONS[campaign.status]}
          <span className={cn("text-xs font-medium px-2 py-0.5 rounded-full capitalize", STATUS_STYLES[campaign.status])}>
            {campaign.status}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-3">
          {[
            { label: "Template", value: campaign.template_name },
            { label: "Audience", value: campaign.audience_count || describeAudience(campaign.audience_filter) },
            { label: "Sent", value: campaign.sent_count || "—" },
            { label: "Delivered", value: campaign.delivered_count || "—" },
            { label: "Read", value: campaign.read_count ? `${campaign.read_count} (${readRate}%)` : "—" },
            { label: "Failed", value: campaign.failed_count || "—" },
          ].map(({ label, value }) => (
            <div key={label} className="bg-gray-50 rounded-lg p-3">
              <div className="text-xs text-gray-400 mb-0.5">{label}</div>
              <div className="text-sm font-medium text-gray-900">{String(value)}</div>
            </div>
          ))}
        </div>

        {campaign.status === "scheduled" && campaign.scheduled_at && (
          <p className="text-sm text-gray-600">Sends on {new Date(campaign.scheduled_at).toLocaleString()}</p>
        )}

        {campaign.sent_count > 0 && (
          <div>
            <div className="text-xs text-gray-500 mb-2">Read Rate</div>
            <div className="h-2 bg-gray-100 rounded-full overflow-hidden">
              <div className="h-full bg-green-400 rounded-full transition-all" style={{ width: `${readRate}%` }} />
            </div>
            <div className="flex justify-between text-xs text-gray-400 mt-1">
              <span>0%</span>
              <span className="text-green-600 font-medium">{readRate}%</span>
              <span>100%</span>
            </div>
          </div>
        )}

        <div className="flex items-center justify-between pt-3 border-t border-gray-100">
          {campaign.status !== "running" && (
            <button onClick={onDelete} className="text-xs text-red-500 hover:text-red-600">Delete</button>
          )}
          <div className="flex gap-2 ml-auto">
            <Button size="sm" onClick={onClose}>Close</Button>
            {campaign.status === "scheduled" && <Button size="sm" onClick={onUnschedule}>Unschedule</Button>}
            {["draft", "scheduled", "paused"].includes(campaign.status) && (
              <Button size="sm" variant="primary" icon={<Send size={13} />} onClick={onSend}>
                {campaign.status === "paused" ? "Resume" : "Send Now"}
              </Button>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
