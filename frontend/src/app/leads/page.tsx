"use client";

import { useEffect, useState } from "react";
import { keepPreviousData, useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { UserPlus, Search, MoreHorizontal, Users } from "lucide-react";
import { contactsApi, leadsApi } from "@/services/api";
import { getApiErrorMessage } from "@/lib/api-error";
import { useAgents } from "@/hooks/useAgents";
import { Avatar, Button, Input, Modal, EmptyState, Card, Select, Spinner, Textarea } from "@/components/ui";
import { cn, STAGE_STYLES, formatRelative } from "@/lib/utils";
import { isAdminOrOwner, useAuthStore } from "@/store/auth.store";
import { toast } from "sonner";
import AppLayout, { Topbar } from "@/components/layout/AppLayout";

const STAGES = ["new", "qualified", "contacted", "won", "lost"];
const STAGE_LABELS: Record<string, string> = {
  new: "New", qualified: "Qualified", contacted: "Contacted", won: "Won", lost: "Lost",
};

interface Lead {
  id: string;
  stage: string;
  source: string;
  notes: string;
  value: number;
  created_at: string;
  contact: { id: string; name: string; phone: string; email: string };
  assigned_agent_id: string | null;
}

export default function LeadsPage() {
  const qc = useQueryClient();
  const [search, setSearch] = useState("");
  const [stageFilter, setStageFilter] = useState<string | null>(null);
  const [contactId, setContactId] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [selectedLead, setSelectedLead] = useState<Lead | null>(null);
  const [editModal, setEditModal] = useState(false);

  // "View lead profile" in the inbox links here with ?contact=
  useEffect(() => setContactId(new URLSearchParams(window.location.search).get("contact")), []);

  const { data: agents = [] } = useAgents();
  const agentName = (id: string | null) => agents.find((a) => a.id === id)?.name;

  const { data: stats } = useQuery({
    queryKey: ["lead-stats"],
    queryFn: () => leadsApi.stats().then((r) => r.data),
  });

  const { data: leads = [], isLoading } = useQuery({
    queryKey: ["leads", stageFilter, search, contactId],
    queryFn: () => leadsApi.list({ stage: stageFilter || undefined, search: search || undefined, contact_id: contactId || undefined, limit: 200 }).then((r) => r.data),
    refetchInterval: 30000,
    placeholderData: keepPreviousData,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["leads"] });
    qc.invalidateQueries({ queryKey: ["lead-stats"] });
  };

  const updateStageMutation = useMutation({
    mutationFn: ({ id, stage }: { id: string; stage: string }) => leadsApi.update(id, { stage }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["lead-stats"] });
      toast.success("Stage updated.");
    },
    onError: () => toast.error("Failed to update stage."),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => leadsApi.delete(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["leads"] });
      qc.invalidateQueries({ queryKey: ["lead-stats"] });
      setSelectedLead(null);
      toast.success("Lead deleted.");
    },
  });

  return (
    <AppLayout>
      <Topbar
        title="Leads"
        actions={
          <Button variant="primary" size="sm" icon={<UserPlus size={13} />} onClick={() => setAddOpen(true)}>
            Add Lead
          </Button>
        }
      />

      <div className="flex-1 overflow-y-auto p-6">
        {/* Stats */}
        <div className="grid grid-cols-5 gap-3 mb-6">
          {STAGES.map((s) => (
            <button
              key={s}
              onClick={() => setStageFilter(stageFilter === s ? null : s)}
              className={cn(
                "bg-white rounded-xl border p-4 text-left transition-all",
                stageFilter === s ? "border-green-400 ring-1 ring-green-400" : "border-gray-100 hover:border-gray-200"
              )}
            >
              <div className="text-xs text-gray-500 mb-1">{STAGE_LABELS[s]}</div>
              <div className="text-2xl font-semibold text-gray-900">
                {stats?.by_stage?.[s] ?? "—"}
              </div>
            </button>
          ))}
        </div>

        {/* Filters */}
        <div className="flex items-center gap-3 mb-4">
          <div className="flex-1 relative max-w-sm">
            <Search size={13} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by name or phone…"
              className="w-full pl-8 pr-3 py-2 text-sm border border-gray-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-green-500/20 focus:border-green-400 bg-white"
            />
          </div>
          {(stageFilter || contactId) && (
            <button onClick={() => { setStageFilter(null); setContactId(null); window.history.replaceState(null, "", "/leads"); }} className="text-xs text-gray-500 hover:text-gray-700 underline">
              Clear filter
            </button>
          )}
          <div className="ml-auto text-xs text-gray-400">{leads.length} leads</div>
        </div>

        {/* Table */}
        <Card>
          {isLoading ? (
            <div className="flex justify-center py-12"><Spinner /></div>
          ) : leads.length === 0 ? (
            <EmptyState
              icon={<Users size={36} />}
              title="No leads found"
              description="Leads are created automatically when contacts submit forms or you add them manually."
              action={<Button variant="primary" size="sm" icon={<UserPlus size={13} />} onClick={() => setAddOpen(true)}>Add Lead</Button>}
            />
          ) : (
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-100">
                  {["Contact", "Phone", "Source", "Stage", "Value", "Assigned", "Added", ""].map((h) => (
                    <th key={h} className="text-left text-xs text-gray-400 font-medium px-4 py-3">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {leads.map((lead: Lead) => (
                  <tr
                    key={lead.id}
                    className="border-b border-gray-50 hover:bg-gray-50 cursor-pointer transition-colors"
                    onClick={() => { setSelectedLead(lead); setEditModal(true); }}
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <Avatar name={lead.contact.name || lead.contact.phone} size="sm" />
                        <div>
                          <div className="text-sm font-medium text-gray-900">{lead.contact.name || "—"}</div>
                          <div className="text-xs text-gray-400">{lead.contact.email || ""}</div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-sm text-gray-600">{lead.contact.phone}</td>
                    <td className="px-4 py-3">
                      <span className="text-xs bg-gray-100 text-gray-600 px-2 py-0.5 rounded-full capitalize">
                        {lead.source?.replace(/_/g, " ") || "—"}
                      </span>
                    </td>
                    <td className="px-4 py-3">
                      <select
                        value={lead.stage}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => updateStageMutation.mutate({ id: lead.id, stage: e.target.value })}
                        className={cn("text-xs font-medium px-2 py-1 rounded-full border-none outline-none cursor-pointer", STAGE_STYLES[lead.stage])}
                      >
                        {STAGES.map((s) => <option key={s} value={s}>{STAGE_LABELS[s]}</option>)}
                      </select>
                    </td>
                    <td className="px-4 py-3 text-sm text-gray-600">
                      {lead.value ? `₹${lead.value.toLocaleString()}` : "—"}
                    </td>
                    <td className="px-4 py-3 text-sm text-gray-600">{agentName(lead.assigned_agent_id) || "—"}</td>
                    <td className="px-4 py-3 text-xs text-gray-400">
                      {formatRelative(lead.created_at)}
                    </td>
                    <td className="px-4 py-3">
                      <button
                        onClick={(e) => { e.stopPropagation(); setSelectedLead(lead); setEditModal(true); }}
                        className="text-gray-400 hover:text-gray-600 p-1 rounded"
                      >
                        <MoreHorizontal size={14} />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>
      </div>

      {/* Lead detail modal */}
      {selectedLead && (
        <LeadDetailModal
          lead={selectedLead}
          open={editModal}
          onClose={() => { setEditModal(false); setSelectedLead(null); }}
          onDelete={() => { if (window.confirm("Delete this lead?")) deleteMutation.mutate(selectedLead.id); }}
          onSaved={refresh}
        />
      )}

      {addOpen && (
        <AddLeadModal onClose={() => setAddOpen(false)} onSaved={() => { setAddOpen(false); refresh(); }} />
      )}
    </AppLayout>
  );
}

function LeadDetailModal({
  lead, open, onClose, onDelete, onSaved,
}: {
  lead: Lead;
  open: boolean;
  onClose: () => void;
  onDelete: () => void;
  onSaved: () => void;
}) {
  const { data: agents = [] } = useAgents();
  const [stage, setStage] = useState(lead.stage);
  const [assignee, setAssignee] = useState(lead.assigned_agent_id || "");
  const [notes, setNotes] = useState(lead.notes || "");
  const [value, setValue] = useState(lead.value?.toString() || "");

  const save = useMutation({
    mutationFn: () =>
      leadsApi.update(lead.id, {
        stage, notes, value: value ? parseFloat(value) : null, assigned_agent_id: assignee || null,
      }),
    onSuccess: () => { toast.success("Lead updated."); onSaved(); onClose(); },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to update lead.")),
  });

  return (
    <Modal open={open} onClose={onClose} title="Lead Details" width="max-w-xl">
      <div className="space-y-4">
        <div className="flex items-center gap-3">
          <Avatar name={lead.contact.name || lead.contact.phone} size="lg" />
          <div>
            <div className="text-base font-semibold text-gray-900">{lead.contact.name || "—"}</div>
            <div className="text-sm text-gray-500">{lead.contact.phone}</div>
          </div>
          <div className="ml-auto">
            <select
              aria-label="Stage"
              value={stage}
              onChange={(e) => setStage(e.target.value)}
              className={cn("text-xs font-medium px-3 py-1.5 rounded-full border-none outline-none cursor-pointer", STAGE_STYLES[stage])}
            >
              {STAGES.map((s) => (
                <option key={s} value={s}>{STAGE_LABELS[s]}</option>
              ))}
            </select>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 text-sm">
          <div className="bg-gray-50 rounded-lg p-3">
            <div className="text-xs text-gray-400 mb-1">Email</div>
            <div className="text-gray-700">{lead.contact.email || "—"}</div>
          </div>
          <div className="bg-gray-50 rounded-lg p-3">
            <div className="text-xs text-gray-400 mb-1">Source</div>
            <div className="text-gray-700 capitalize">{lead.source?.replace(/_/g, " ") || "—"}</div>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3">
          <Input label="Deal Value (₹)" type="number" min={0} value={value} onChange={(e) => setValue(e.target.value)} placeholder="e.g. 25000" />
          <Select
            label="Assigned To"
            value={assignee}
            onChange={(e) => setAssignee(e.target.value)}
            options={[{ value: "", label: "Nobody" }, ...agents.map((a) => ({ value: a.id, label: a.name }))]}
          />
        </div>
        <Textarea label="Notes" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Add notes about this lead…" />

        <div className="flex items-center justify-between pt-2 border-t border-gray-100">
          <button onClick={onDelete} className="text-xs text-red-500 hover:text-red-600">Delete lead</button>
          <div className="flex gap-2">
            <Button size="sm" onClick={onClose}>Cancel</Button>
            <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate()}>
              Save Changes
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

function AddLeadModal({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const isManager = useAuthStore((s) => !!s.user && isAdminOrOwner(s.user.role));
  const [search, setSearch] = useState("");
  const [contactId, setContactId] = useState("");
  const [isNew, setIsNew] = useState(false);
  const [person, setPerson] = useState({ phone: "", name: "" });
  const [stage, setStage] = useState("new");
  const [value, setValue] = useState("");
  const [notes, setNotes] = useState("");

  const { data: matches = [] } = useQuery({
    queryKey: ["contacts", "picker", search],
    queryFn: () => contactsApi.list({ search: search || undefined, limit: 20 }).then((r) => r.data.contacts),
    enabled: !isNew,
    placeholderData: keepPreviousData,
  });

  const save = useMutation({
    mutationFn: async () => {
      let id = contactId;
      if (isNew) {
        id = (await contactsApi.create({ phone: person.phone, name: person.name.trim() || null })).data.id;
        // If saving the lead fails, a retry must reuse this contact.
        setContactId(id);
        setIsNew(false);
      }
      await leadsApi.create({
        contact_id: id, stage, source: "manual", notes: notes || undefined, value: value ? parseFloat(value) : null,
      });
    },
    onSuccess: () => { toast.success("Lead added."); onSaved(); },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to add lead.")),
  });

  return (
    <Modal open onClose={onClose} title="Add Lead">
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (!isNew && !contactId) { toast.error("Choose a contact."); return; }
          save.mutate();
        }}
      >
        {isNew ? (
          <div className="grid grid-cols-2 gap-3">
            <Input label="Phone (with country code)" value={person.phone} onChange={(e) => setPerson({ ...person, phone: e.target.value })} placeholder="+91 98765 43210" required />
            <Input label="Name" value={person.name} onChange={(e) => setPerson({ ...person, name: e.target.value })} />
          </div>
        ) : (
          <>
            <Input label="Find a contact" value={search} onChange={(e) => { setSearch(e.target.value); setContactId(""); }} placeholder="Name, phone or email" />
            <Select
              label="Contact"
              value={contactId}
              onChange={(e) => setContactId(e.target.value)}
              options={[
                { value: "", label: matches.length ? "Choose a contact…" : "No contacts match" },
                ...matches.map((c) => ({ value: c.id, label: c.name ? `${c.name} (${c.phone})` : c.phone })),
              ]}
            />
          </>
        )}
        {isManager && (
          <button type="button" onClick={() => setIsNew(!isNew)} className="text-xs text-green-600 hover:underline">
            {isNew ? "Choose an existing contact" : "Add someone new"}
          </button>
        )}
        <div className="grid grid-cols-2 gap-3">
          <Select label="Stage" value={stage} onChange={(e) => setStage(e.target.value)} options={STAGES.map((s) => ({ value: s, label: STAGE_LABELS[s] }))} />
          <Input label="Deal Value (₹)" type="number" min={0} value={value} onChange={(e) => setValue(e.target.value)} />
        </div>
        <Textarea label="Notes" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
        <div className="flex justify-end gap-2 pt-2 border-t border-gray-100">
          <Button type="button" size="sm" onClick={onClose}>Cancel</Button>
          <Button type="submit" size="sm" variant="primary" loading={save.isPending}>Add Lead</Button>
        </div>
      </form>
    </Modal>
  );
}
