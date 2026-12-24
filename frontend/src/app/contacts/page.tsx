"use client";

import { useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Contact as ContactIcon, Edit2, Plus, Search, Trash2, Upload } from "lucide-react";
import { toast } from "sonner";
import { Contact, contactsApi } from "@/services/api";
import { getApiErrorMessage } from "@/lib/api-error";
import { formatRelative } from "@/lib/utils";
import { isAdminOrOwner, useAuthStore } from "@/store/auth.store";
import { Avatar, Button, Card, EmptyState, Input, Modal, Spinner } from "@/components/ui";
import AppLayout, { Topbar } from "@/components/layout/AppLayout";

const PAGE_SIZE = 50;

export default function ContactsPage() {
  const qc = useQueryClient();
  const role = useAuthStore((s) => s.user?.role);
  const canManage = !!role && isAdminOrOwner(role);
  const fileInput = useRef<HTMLInputElement>(null);
  const [search, setSearch] = useState("");
  const [tag, setTag] = useState("");
  const [page, setPage] = useState(0);
  const [editing, setEditing] = useState<Contact | "new" | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ["contacts", search, tag, page],
    queryFn: () =>
      contactsApi
        .list({ search: search || undefined, tag: tag || undefined, skip: page * PAGE_SIZE, limit: PAGE_SIZE })
        .then((r) => r.data),
    placeholderData: keepPreviousData,
  });
  const { data: tags = [] } = useQuery({
    queryKey: ["contact-tags"],
    queryFn: () => contactsApi.tags().then((r) => r.data),
  });

  const contacts = data?.contacts ?? [];
  const total = data?.total ?? 0;
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["contacts"] });
    qc.invalidateQueries({ queryKey: ["contact-tags"] });
  };

  const deleteMutation = useMutation({
    mutationFn: (id: string) => contactsApi.delete(id),
    onSuccess: () => { refresh(); toast.success("Contact deleted."); },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to delete contact.")),
  });

  const importMutation = useMutation({
    mutationFn: (file: File) => contactsApi.importCsv(file),
    onSuccess: ({ data: result }) => {
      refresh();
      toast.success(`${result.created} contacts added, ${result.skipped} already existed.`);
      if (result.errors.length) {
        toast.warning("Some rows were not imported", { description: result.errors.slice(0, 5).join("\n"), duration: 15_000 });
      }
    },
    onError: (err) => toast.error(getApiErrorMessage(err, "Import failed.")),
  });

  return (
    <AppLayout>
      <Topbar
        title="Contacts"
        actions={canManage && (
          <>
            <input
              ref={fileInput}
              type="file"
              accept=".csv"
              aria-label="CSV file"
              className="hidden"
              onChange={(e) => {
                const file = e.target.files?.[0];
                if (file) importMutation.mutate(file);
                e.target.value = "";
              }}
            />
            <Button
              size="sm"
              icon={<Upload size={13} />}
              loading={importMutation.isPending}
              title="Columns: phone, name, email, city, tags"
              onClick={() => fileInput.current?.click()}
            >
              Import CSV
            </Button>
            <Button variant="primary" size="sm" icon={<Plus size={13} />} onClick={() => setEditing("new")}>
              Add Contact
            </Button>
          </>
        )}
      />

      <div className="flex-1 overflow-y-auto p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="max-w-sm flex-1">
            <Input
              icon={<Search size={13} />}
              aria-label="Search contacts"
              placeholder="Search by name, phone or email…"
              value={search}
              onChange={(e) => { setSearch(e.target.value); setPage(0); }}
            />
          </div>
          <select
            aria-label="Filter by tag"
            value={tag}
            onChange={(e) => { setTag(e.target.value); setPage(0); }}
            className="px-3 py-2 text-sm border border-gray-200 rounded-lg bg-white focus:outline-none focus:ring-2 focus:ring-green-500/20"
          >
            <option value="">All tags</option>
            {tags.map((t) => <option key={t} value={t}>{t}</option>)}
          </select>
          <div className="ml-auto text-xs text-gray-400">{total.toLocaleString()} contacts</div>
        </div>

        <Card>
          {isLoading ? (
            <div className="flex justify-center py-12"><Spinner /></div>
          ) : contacts.length === 0 ? (
            <EmptyState
              icon={<ContactIcon size={36} />}
              title="No contacts found"
              description={
                search || tag
                  ? "Try a different search or tag."
                  : "Anyone who messages you is added here. You can also import a CSV with a phone column."
              }
            />
          ) : (
            <table className="w-full">
              <thead>
                <tr className="border-b border-gray-100">
                  {["Contact", "Phone", "City", "Tags", "Added", ""].map((h) => (
                    <th key={h} className="text-left text-xs text-gray-400 font-medium px-4 py-3">{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {contacts.map((c) => (
                  <tr key={c.id} className="border-b border-gray-50 hover:bg-gray-50 transition-colors">
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <Avatar name={c.name || c.phone} size="sm" />
                        <div>
                          <div className="text-sm font-medium text-gray-900">{c.name || "—"}</div>
                          <div className="text-xs text-gray-400">{c.email}</div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-sm text-gray-600">
                      {c.phone}
                      {c.opted_out && (
                        <span className="ml-2 text-[10px] bg-red-50 text-red-600 px-2 py-0.5 rounded-full font-medium">Opted out</span>
                      )}
                    </td>
                    <td className="px-4 py-3 text-sm text-gray-600">{c.city || "—"}</td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1">
                        {c.tags?.map((t) => (
                          <span key={t} className="text-[10px] bg-gray-100 text-gray-600 px-2 py-0.5 rounded-full">{t}</span>
                        ))}
                      </div>
                    </td>
                    <td className="px-4 py-3 text-xs text-gray-400">{formatRelative(c.created_at)}</td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1">
                        <button
                          aria-label={`Edit ${c.name || c.phone}`}
                          onClick={() => setEditing(c)}
                          className="p-1.5 rounded text-gray-400 hover:text-gray-600"
                        >
                          <Edit2 size={13} />
                        </button>
                        {canManage && (
                          <button
                            aria-label={`Delete ${c.name || c.phone}`}
                            onClick={() => {
                              if (window.confirm(`Delete ${c.name || c.phone}? Their conversations and leads are deleted too.`)) {
                                deleteMutation.mutate(c.id);
                              }
                            }}
                            className="p-1.5 rounded text-gray-400 hover:text-red-500"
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

        {pages > 1 && (
          <div className="flex items-center justify-end gap-3 mt-4 text-xs text-gray-500">
            <Button size="sm" disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button>
            Page {page + 1} of {pages}
            <Button size="sm" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        )}
      </div>

      {editing && (
        <ContactModal
          contact={editing === "new" ? null : editing}
          onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); refresh(); }}
        />
      )}
    </AppLayout>
  );
}

function ContactModal({ contact, onClose, onSaved }: { contact: Contact | null; onClose: () => void; onSaved: () => void }) {
  const [form, setForm] = useState({
    phone: contact?.phone || "",
    name: contact?.name || "",
    email: contact?.email || "",
    city: contact?.city || "",
    tags: contact?.tags?.join(", ") || "",
    opted_out: contact?.opted_out || false,
  });
  const set = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [key]: e.target.value });

  const save = useMutation({
    mutationFn: async () => {
      const details = {
        name: form.name.trim() || null,
        email: form.email.trim() || null,
        city: form.city.trim() || null,
        tags: form.tags.split(",").map((t) => t.trim()).filter(Boolean),
      };
      if (contact) await contactsApi.update(contact.id, { ...details, opted_out: form.opted_out });
      else await contactsApi.create({ ...details, phone: form.phone });
    },
    onSuccess: () => { toast.success(contact ? "Contact updated." : "Contact added."); onSaved(); },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to save contact.")),
  });

  return (
    <Modal open onClose={onClose} title={contact ? "Edit Contact" : "Add Contact"}>
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
        <Input label="Phone (with country code)" value={form.phone} onChange={set("phone")} placeholder="+91 98765 43210" disabled={!!contact} required />
        <Input label="Name" value={form.name} onChange={set("name")} />
        <div className="grid grid-cols-2 gap-3">
          <Input label="Email" type="email" value={form.email} onChange={set("email")} />
          <Input label="City" value={form.city} onChange={set("city")} />
        </div>
        <Input label="Tags (comma separated)" value={form.tags} onChange={set("tags")} placeholder="vip, mumbai" />
        {contact && (
          <label className="flex items-center gap-2 text-sm text-gray-700">
            <input type="checkbox" checked={form.opted_out} onChange={(e) => setForm({ ...form, opted_out: e.target.checked })} />
            Opted out of campaigns
          </label>
        )}
        <div className="flex justify-end gap-2 pt-2 border-t border-gray-100">
          <Button type="button" size="sm" onClick={onClose}>Cancel</Button>
          <Button type="submit" size="sm" variant="primary" loading={save.isPending}>Save</Button>
        </div>
      </form>
    </Modal>
  );
}
