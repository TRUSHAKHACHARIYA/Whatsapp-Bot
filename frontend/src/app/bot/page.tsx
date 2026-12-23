"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Bot, Plus, Play, Square, Trash2, Save, MessageSquare,
  List, HelpCircle, FileText, Headset, AlertCircle, FlaskConical, ClipboardList, X, Send
} from "lucide-react";
import { apiClient } from "@/services/api";
import { Button, Input, Modal, EmptyState, Select, Spinner, Textarea } from "@/components/ui";
import { cn } from "@/lib/utils";
import { getApiErrorMessage } from "@/lib/api-error";
import { toast } from "sonner";
import AppLayout, { Topbar } from "@/components/layout/AppLayout";

const NODE_TYPES = [
  { type: "welcome", label: "Welcome Message", icon: MessageSquare, color: "text-green-600", bg: "bg-green-50", desc: "First message when user starts" },
  { type: "menu", label: "Menu Node", icon: List, color: "text-blue-600", bg: "bg-blue-50", desc: "Options the customer can tap" },
  { type: "text", label: "Text Message", icon: MessageSquare, color: "text-gray-600", bg: "bg-gray-100", desc: "Send a plain text reply" },
  { type: "faq", label: "FAQ Match", icon: HelpCircle, color: "text-purple-600", bg: "bg-purple-50", desc: "Invite a question for the FAQs" },
  { type: "collect_info", label: "Collect Info", icon: FileText, color: "text-amber-600", bg: "bg-amber-50", desc: "Ask one question, save a lead" },
  { type: "form", label: "Lead Form", icon: ClipboardList, color: "text-teal-600", bg: "bg-teal-50", desc: "Ask a form, one field at a time" },
  { type: "agent_handoff", label: "Agent Handoff", icon: Headset, color: "text-red-600", bg: "bg-red-50", desc: "Escalate to human agent" },
  { type: "fallback", label: "Fallback", icon: AlertCircle, color: "text-gray-500", bg: "bg-gray-100", desc: "When nothing else matches" },
];

interface MenuOption {
  id: string;
  label: string;
  target_node_id: string | null;
}

interface FlowNode {
  id: string;
  type: string;
  data: Record<string, any>;
  position?: { x: number; y: number };
}

interface BotFlow {
  id: string;
  name: string;
  is_active: boolean;
  node_count: number;
  updated_at: string;
}

export default function BotPage() {
  const qc = useQueryClient();
  const [selectedFlow, setSelectedFlow] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [testOpen, setTestOpen] = useState(false);
  const [newFlowName, setNewFlowName] = useState("");

  const { data: flows = [], isLoading } = useQuery({
    queryKey: ["bot-flows"],
    queryFn: () => apiClient.get("/bot/flows").then((r) => r.data),
  });

  const { data: flowDetail } = useQuery({
    queryKey: ["bot-flow", selectedFlow],
    queryFn: () => apiClient.get(`/bot/flows/${selectedFlow}`).then((r) => r.data),
    enabled: !!selectedFlow,
  });

  const { data: templates = [] } = useQuery<{ key: string; name: string; description: string }[]>({
    queryKey: ["bot-templates"],
    queryFn: () => apiClient.get("/bot/templates").then((r) => r.data),
    enabled: createOpen,
  });

  const refreshFlows = () => {
    qc.invalidateQueries({ queryKey: ["bot-flows"] });
    qc.invalidateQueries({ queryKey: ["bot-flow"] });
  };

  // The editor reports unsaved edits, so they are not lost by switching flows
  // and are saved before testing or going live.
  const [dirty, setDirty] = useState(false);
  const saveRef = useRef<(() => Promise<boolean>) | null>(null);
  const saved = async () => !dirty || !saveRef.current || saveRef.current();
  const chooseFlow = (id: string | null) => {
    if (id === selectedFlow) return;
    if (dirty && !window.confirm("Leave without saving your changes to this flow?")) return;
    setDirty(false);
    setSelectedFlow(id);
  };

  const createMutation = useMutation({
    mutationFn: ({ name, template }: { name?: string; template?: string }) =>
      apiClient.post(
        template ? "/bot/flows/from-template" : "/bot/flows",
        template ? { template_key: template } : { name }
      ),
    onSuccess: (res) => {
      qc.invalidateQueries({ queryKey: ["bot-flows"] });
      setDirty(false);
      setSelectedFlow(res.data.id);
      setCreateOpen(false);
      setNewFlowName("");
      toast.success("Flow created.");
    },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to create flow.")),
  });

  const activateMutation = useMutation({
    mutationFn: (id: string) => apiClient.post(`/bot/flows/${id}/activate`),
    onSuccess: () => {
      refreshFlows();
      toast.success("Flow activated! Bot is now live.");
    },
    onError: (err: unknown) => toast.error(getApiErrorMessage(err, "Cannot activate empty flow.")),
  });

  const deactivateMutation = useMutation({
    mutationFn: (id: string) => apiClient.post(`/bot/flows/${id}/deactivate`),
    onSuccess: () => {
      refreshFlows();
      toast.success("Flow deactivated.");
    },
    onError: (err) => toast.error(getApiErrorMessage(err, "Failed to deactivate.")),
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => apiClient.delete(`/bot/flows/${id}`),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["bot-flows"] });
      setDirty(false);
      setSelectedFlow(null);
      toast.success("Flow deleted.");
    },
    onError: (err: unknown) => toast.error(getApiErrorMessage(err, "Deactivate the flow first.")),
  });

  const activeFlow = flows.find((f: BotFlow) => f.is_active);

  return (
    <AppLayout>
      <Topbar
        title="Bot Builder"
        actions={
          <div className="flex items-center gap-2">
            {selectedFlow && flowDetail && (
              <>
                <Button
                  size="sm"
                  icon={<FlaskConical size={13} />}
                  onClick={async () => { if (await saved()) setTestOpen(true); }}
                >
                  Test Flow
                </Button>
                {flowDetail.is_active ? (
                  <Button
                    size="sm"
                    icon={<Square size={13} />}
                    onClick={() => deactivateMutation.mutate(selectedFlow)}
                    loading={deactivateMutation.isPending}
                  >
                    Deactivate
                  </Button>
                ) : (
                  <Button
                    size="sm"
                    variant="primary"
                    icon={<Play size={13} />}
                    onClick={async () => { if (await saved()) activateMutation.mutate(selectedFlow); }}
                    loading={activateMutation.isPending}
                  >
                    Activate
                  </Button>
                )}
              </>
            )}
            <Button variant="primary" size="sm" icon={<Plus size={13} />} onClick={() => setCreateOpen(true)}>
              New Flow
            </Button>
          </div>
        }
      />

      <div className="flex-1 overflow-hidden flex">
        {/* Flow list sidebar */}
        <div className="w-64 bg-white border-r border-gray-100 flex flex-col flex-shrink-0">
          <div className="p-3 border-b border-gray-100">
            {activeFlow ? (
              <div className="flex items-center gap-2 bg-green-50 rounded-lg px-3 py-2">
                <div className="w-2 h-2 rounded-full bg-green-500 animate-pulse" />
                <div className="min-w-0">
                  <div className="text-xs font-medium text-green-700 truncate">{activeFlow.name}</div>
                  <div className="text-[10px] text-green-600">Bot is live</div>
                </div>
              </div>
            ) : (
              <div className="flex items-center gap-2 bg-gray-50 rounded-lg px-3 py-2">
                <div className="w-2 h-2 rounded-full bg-gray-400" />
                <div className="text-xs text-gray-500">No active flow</div>
              </div>
            )}
          </div>

          <div className="flex-1 overflow-y-auto p-2">
            {isLoading ? (
              <div className="flex justify-center py-6"><Spinner /></div>
            ) : flows.length === 0 ? (
              <div className="text-center py-8">
                <p className="text-xs text-gray-400">No flows yet.</p>
                <button onClick={() => setCreateOpen(true)} className="text-xs text-green-600 mt-1 hover:underline">
                  Create your first flow
                </button>
              </div>
            ) : (
              flows.map((flow: BotFlow) => (
                <button
                  key={flow.id}
                  onClick={() => chooseFlow(flow.id)}
                  className={cn(
                    "w-full text-left px-3 py-2.5 rounded-lg mb-1 transition-colors",
                    selectedFlow === flow.id ? "bg-green-50" : "hover:bg-gray-50"
                  )}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-sm font-medium text-gray-900 truncate">{flow.name}</span>
                    {flow.is_active && (
                      <span className="w-1.5 h-1.5 rounded-full bg-green-500 flex-shrink-0 ml-1" />
                    )}
                  </div>
                  <div className="text-xs text-gray-400 mt-0.5">{flow.node_count} nodes</div>
                </button>
              ))
            )}
          </div>
        </div>

        {/* Flow editor */}
        {selectedFlow && flowDetail?.id === selectedFlow ? (
          <FlowEditor
            key={flowDetail.id}
            flow={flowDetail}
            onDirtyChange={setDirty}
            saveRef={saveRef}
            onSaved={refreshFlows}
            onDelete={() => {
              if (window.confirm("Delete this flow?")) deleteMutation.mutate(selectedFlow);
            }}
          />
        ) : (
          <div className="flex-1 flex items-center justify-center bg-gray-50">
            <EmptyState
              icon={<Bot size={40} />}
              title="Select or create a flow"
              description="Build menu-based bot flows that automatically handle customer conversations."
              action={
                <Button variant="primary" size="sm" icon={<Plus size={13} />} onClick={() => setCreateOpen(true)}>
                  New Flow
                </Button>
              }
            />
          </div>
        )}
      </div>

      {/* Create modal */}
      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="New Bot Flow">
        <div className="space-y-4">
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => { e.preventDefault(); createMutation.mutate({ name: newFlowName.trim() }); }}
          >
            <Input label="Start empty" value={newFlowName} onChange={(e) => setNewFlowName(e.target.value)} placeholder="Flow name, e.g. Acme Furniture Bot" />
            <Button type="submit" variant="primary" disabled={!newFlowName.trim() || createMutation.isPending}>Create</Button>
          </form>
          <div className="border-t border-gray-100 pt-4">
            <div className="text-xs text-gray-500 mb-2">Or start from a template</div>
            <div className="grid grid-cols-2 gap-2">
              {templates.map((t) => (
                <button
                  key={t.key}
                  disabled={createMutation.isPending}
                  onClick={() => createMutation.mutate({ template: t.key })}
                  className="text-left border border-gray-200 rounded-lg p-3 hover:border-green-400 hover:bg-green-50 transition-colors disabled:opacity-50"
                >
                  <div className="text-sm font-medium text-gray-900">{t.name}</div>
                  <div className="text-xs text-gray-400 mt-0.5">{t.description}</div>
                </button>
              ))}
            </div>
          </div>
        </div>
      </Modal>

      {/* Test modal */}
      {selectedFlow && testOpen && (
        <TestFlowModal flowId={selectedFlow} open={testOpen} onClose={() => setTestOpen(false)} />
      )}
    </AppLayout>
  );
}

// ─── Flow Editor ──────────────────────────────────────────────────────────────

function FlowEditor({
  flow,
  onSaved,
  onDelete,
  onDirtyChange,
  saveRef,
}: {
  flow: { id: string; name: string; is_active: boolean; flow_data?: { nodes?: FlowNode[] } };
  onSaved: () => void;
  onDelete: () => void;
  onDirtyChange: (dirty: boolean) => void;
  saveRef: React.MutableRefObject<(() => Promise<boolean>) | null>;
}) {
  const [nodes, setNodesState] = useState<FlowNode[]>(flow.flow_data?.nodes || []);
  const [saving, setSaving] = useState(false);
  const [addNodeType, setAddNodeType] = useState<string | null>(null);
  const [nodeForm, setNodeForm] = useState<Record<string, any>>({});

  const setNodes = (next: FlowNode[]) => {
    setNodesState(next);
    onDirtyChange(true);
  };

  const handleSave = async (): Promise<boolean> => {
    setSaving(true);
    try {
      await apiClient.post(`/bot/flows/${flow.id}/save`, {
        nodes: nodes.map((n, i) => ({ ...n, position: { x: 300, y: i * 140 } })),
        edges: buildEdges(nodes),
      });
      toast.success("Flow saved.");
      onDirtyChange(false);
      onSaved();
      return true;
    } catch (err) {
      toast.error(getApiErrorMessage(err, "Failed to save flow."));
      return false;
    } finally {
      setSaving(false);
    }
  };
  useEffect(() => {
    saveRef.current = handleSave;
    return () => { saveRef.current = null; };
  });

  const handleAddNode = () => {
    if (!addNodeType) return;
    const newNode: FlowNode = {
      id: `node_${Date.now()}`,
      type: addNodeType,
      data: nodeForm,
    };
    setNodes([...nodes, newNode]);
    setAddNodeType(null);
    setNodeForm({});
  };

  const removeNode = (id: string) =>
    setNodes(
      nodes
        .filter((n) => n.id !== id)
        // Menu options that led here now lead nowhere, and the editor says so
        .map((n) =>
          n.type === "menu"
            ? {
                ...n,
                data: {
                  ...n.data,
                  options: (n.data.options || []).map((o: MenuOption) =>
                    o.target_node_id === id ? { ...o, target_node_id: null } : o
                  ),
                },
              }
            : n
        )
    );

  const moveNode = (id: string, dir: "up" | "down") => {
    const idx = nodes.findIndex((n) => n.id === id);
    if (dir === "up" && idx > 0) {
      const n = [...nodes];
      [n[idx - 1], n[idx]] = [n[idx], n[idx - 1]];
      setNodes(n);
    } else if (dir === "down" && idx < nodes.length - 1) {
      const n = [...nodes];
      [n[idx], n[idx + 1]] = [n[idx + 1], n[idx]];
      setNodes(n);
    }
  };

  return (
    <div className="flex-1 flex overflow-hidden">
      {/* Node palette */}
      <div className="w-56 bg-white border-r border-gray-100 overflow-y-auto flex-shrink-0 p-3">
        <div className="text-xs font-medium text-gray-400 uppercase tracking-wider mb-3 px-1">Add Node</div>
        {NODE_TYPES.map((nt) => (
          <button
            key={nt.type}
            onClick={() => { setAddNodeType(nt.type); setNodeForm({}); }}
            className="w-full flex items-center gap-2.5 px-3 py-2.5 rounded-lg hover:bg-gray-50 transition-colors mb-1 text-left"
          >
            <div className={cn("w-7 h-7 rounded-lg flex items-center justify-center flex-shrink-0", nt.bg)}>
              <nt.icon size={14} className={nt.color} />
            </div>
            <div className="min-w-0">
              <div className="text-xs font-medium text-gray-800">{nt.label}</div>
              <div className="text-[10px] text-gray-400 truncate">{nt.desc}</div>
            </div>
          </button>
        ))}
      </div>

      {/* Canvas */}
      <div className="flex-1 overflow-y-auto bg-gray-50 p-6">
        <div className="max-w-xl mx-auto space-y-3">
          {/* Toolbar */}
          <div className="flex items-center justify-between mb-4">
            <div className="text-sm font-medium text-gray-700">
              {flow.name}
              {flow.is_active && (
                <span className="ml-2 text-xs bg-green-50 text-green-700 px-2 py-0.5 rounded-full">Active</span>
              )}
            </div>
            <div className="flex gap-2">
              <Button size="sm" variant="danger" icon={<Trash2 size={12} />} onClick={onDelete}>Delete</Button>
              <Button size="sm" variant="primary" icon={<Save size={12} />} loading={saving} onClick={() => handleSave()}>Save Flow</Button>
            </div>
          </div>

          {/* Start marker */}
          <div className="flex justify-center mb-2">
            <div className="text-xs bg-green-500 text-white px-3 py-1 rounded-full font-medium">
              ▶ START
            </div>
          </div>
          <p className="text-xs text-gray-400 text-center pb-2">
            Customers get the welcome message and the first menu. Each menu option leads to the step you choose.
          </p>

          {/* Nodes */}
          {nodes.length === 0 ? (
            <div className="text-center py-16 text-sm text-gray-400">
              Click a node type on the left to add it to the flow.
            </div>
          ) : (
            nodes.map((node, idx) => {
              const nt = NODE_TYPES.find((t) => t.type === node.type);
              return (
                <div key={node.id}>
                  <NodeCard
                    node={node}
                    nodes={nodes}
                    nt={nt}
                    idx={idx}
                    total={nodes.length}
                    onMoveUp={() => moveNode(node.id, "up")}
                    onMoveDown={() => moveNode(node.id, "down")}
                    onRemove={() => removeNode(node.id)}
                    onUpdate={(data) => setNodes(nodes.map((n) => n.id === node.id ? { ...n, data } : n))}
                  />
                </div>
              );
            })
          )}
        </div>
      </div>

      {/* Add node modal */}
      {addNodeType && (
        <AddNodeModal
          type={addNodeType}
          nodes={nodes}
          form={nodeForm}
          setForm={setNodeForm}
          onAdd={handleAddNode}
          onClose={() => setAddNodeType(null)}
        />
      )}
    </div>
  );
}

// ─── Node Card ────────────────────────────────────────────────────────────────

function NodeCard({
  node, nodes, nt, idx, total, onMoveUp, onMoveDown, onRemove, onUpdate,
}: {
  node: FlowNode;
  nodes: FlowNode[];
  nt: any;
  idx: number;
  total: number;
  onMoveUp: () => void;
  onMoveDown: () => void;
  onRemove: () => void;
  onUpdate: (data: any) => void;
}) {
  const [editing, setEditing] = useState(false);

  return (
    <div className={cn("bg-white rounded-xl border shadow-sm overflow-hidden", nt?.type === "welcome" ? "border-green-300" : "border-gray-200")}>
      <div className="flex items-center gap-3 px-4 py-3">
        <div className={cn("w-8 h-8 rounded-lg flex items-center justify-center flex-shrink-0", nt?.bg || "bg-gray-100")}>
          {nt && <nt.icon size={15} className={nt.color} />}
        </div>
        <div className="flex-1 min-w-0">
          <div className="text-sm font-medium text-gray-900">{nt?.label || node.type}</div>
          <div className="text-xs text-gray-400 truncate">
            {nodePreview(node)}
          </div>
          {deadEnds(node, nodes) > 0 && (
            <div className="text-xs text-red-500">{deadEnds(node, nodes)} option(s) do not lead anywhere yet</div>
          )}
        </div>
        <div className="flex items-center gap-1 flex-shrink-0">
          {idx > 0 && (
            <button onClick={onMoveUp} aria-label="Move up" className="p-1 text-gray-400 hover:text-gray-600 text-xs">↑</button>
          )}
          {idx < total - 1 && (
            <button onClick={onMoveDown} aria-label="Move down" className="p-1 text-gray-400 hover:text-gray-600 text-xs">↓</button>
          )}
          <button onClick={() => setEditing(!editing)} aria-label="Edit" className="p-1 text-gray-400 hover:text-blue-500 text-xs">✎</button>
          <button onClick={onRemove} aria-label="Remove" className="p-1 text-gray-400 hover:text-red-500">
            <Trash2 size={12} />
          </button>
        </div>
      </div>

      {editing && (
        <div className="border-t border-gray-100 px-4 py-3 bg-gray-50">
          <NodeDataEditor nodeId={node.id} nodes={nodes} type={node.type} data={node.data} onChange={onUpdate} />
        </div>
      )}
    </div>
  );
}

function deadEnds(node: FlowNode, nodes: FlowNode[]): number {
  if (node.type !== "menu") return 0;
  return (node.data.options || []).filter((o: MenuOption) => !nodes.some((n) => n.id === o.target_node_id)).length;
}

function nodeName(node: FlowNode): string {
  const label = NODE_TYPES.find((t) => t.type === node.type)?.label || node.type;
  const text = node.data.text || node.data.prompt || node.data.message || node.data.body || node.data.intro;
  return text ? `${label}: ${text.slice(0, 40)}` : label;
}

function nodePreview(node: FlowNode): string {
  switch (node.type) {
    case "welcome":
    case "text":
      return node.data.text?.slice(0, 60) || "No text set";
    case "menu":
      return `${(node.data.options || []).length} options: ${(node.data.options || []).map((o: any) => o.label).join(", ")}`;
    case "agent_handoff":
      return node.data.message || "Connecting to agent…";
    case "faq":
      return node.data.text || "Sure, what would you like to know?";
    case "collect_info":
      return node.data.prompt || "Collect lead information";
    case "form":
      return node.data.form_id ? node.data.intro || "Asks the form's questions one by one" : "No form selected";
    case "fallback":
      return node.data.text || "Sorry, I didn't understand that.";
    default:
      return "";
  }
}

// ─── Node data editor ─────────────────────────────────────────────────────────

function NodeDataEditor({
  type, data, onChange, nodes, nodeId,
}: {
  type: string;
  data: Record<string, any>;
  onChange: (d: Record<string, any>) => void;
  nodes: FlowNode[];
  nodeId?: string;
}) {
  const field = (key: string) => ({
    value: data[key] || "",
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange({ ...data, [key]: e.target.value }),
  });

  switch (type) {
    case "welcome":
    case "text":
      return <Textarea label="Message" rows={3} placeholder="Message text…" {...field("text")} />;
    case "fallback":
      return <Textarea label="Message" rows={3} placeholder="Sorry, I didn't quite understand that. Reply *menu* to see all options." {...field("text")} />;
    case "faq":
      return (
        <div className="space-y-2">
          <Textarea label="Message" rows={2} placeholder="Sure, what would you like to know?" {...field("text")} />
          <p className="text-xs text-gray-400">
            The customer&apos;s next message is matched against your FAQ keywords. FAQs also answer without this step.
          </p>
        </div>
      );
    case "menu":
      return <MenuEditor data={data} onChange={onChange} targets={nodes.filter((n) => n.id !== nodeId)} />;
    case "agent_handoff":
      return <Input label="Message before handing off" placeholder="Connecting you with our team…" {...field("message")} />;
    case "collect_info":
      return (
        <div className="space-y-2">
          <Input label="Question" placeholder="Please share your name and what you need…" {...field("prompt")} />
          <Input label="Reply after they answer" placeholder="Thanks! We'll get back to you shortly." {...field("confirmation")} />
          <p className="text-xs text-gray-400">The answer is saved as the notes of a new lead.</p>
        </div>
      );
    case "form":
      return <FormStepEditor data={data} onChange={onChange} />;
    default:
      return <p className="text-xs text-gray-400">No editable data for this node type.</p>;
  }
}

function FormStepEditor({ data, onChange }: { data: Record<string, any>; onChange: (d: Record<string, any>) => void }) {
  const { data: forms = [] } = useQuery<{ id: string; name: string; is_active: boolean; field_count: number }[]>({
    queryKey: ["forms"],
    queryFn: () => apiClient.get("/forms/").then((r) => r.data),
  });
  const chosen = forms.find((f) => f.id === data.form_id);
  return (
    <div className="space-y-2">
      <Select
        label="Form"
        value={data.form_id || ""}
        onChange={(e) => onChange({ ...data, form_id: e.target.value })}
        options={[{ value: "", label: "Choose a form…" }, ...forms.map((f) => ({ value: f.id, label: f.name }))]}
      />
      {chosen && (!chosen.is_active || !chosen.field_count) && (
        <p className="text-xs text-red-500">This form is {chosen.is_active ? "empty" : "switched off"}, so the bot cannot ask it yet.</p>
      )}
      <Input label="Message before the first question (optional)" value={data.intro || ""} onChange={(e) => onChange({ ...data, intro: e.target.value })} />
      <Input label="Reply when finished" placeholder="Thanks! We'll get back to you shortly." value={data.confirmation || ""} onChange={(e) => onChange({ ...data, confirmation: e.target.value })} />
    </div>
  );
}

function MenuEditor({
  data, onChange, targets,
}: {
  data: Record<string, any>;
  onChange: (d: Record<string, any>) => void;
  targets: FlowNode[];
}) {
  const options: MenuOption[] = data.options || [];
  const setOptions = (next: MenuOption[]) => onChange({ ...data, options: next });
  const update = (i: number, changes: Partial<MenuOption>) =>
    setOptions(options.map((o, k) => (k === i ? { ...o, ...changes } : o)));

  return (
    <div className="space-y-2">
      <Textarea label="Menu message" rows={2} value={data.body || ""} onChange={(e) => onChange({ ...data, body: e.target.value })} placeholder="How can we help you today?" />
      <div className="text-xs text-gray-500">Options, and the step each one leads to</div>
      {options.map((option, i) => (
        <div key={option.id} className="flex items-center gap-2">
          <Input aria-label={`Option ${i + 1}`} value={option.label} onChange={(e) => update(i, { label: e.target.value })} placeholder="Label" />
          <Select
            aria-label={`Option ${i + 1} leads to`}
            value={targets.some((n) => n.id === option.target_node_id) ? option.target_node_id! : ""}
            onChange={(e) => update(i, { target_node_id: e.target.value || null })}
            options={[{ value: "", label: "Choose a step…" }, ...targets.map((n) => ({ value: n.id, label: nodeName(n) }))]}
          />
          <button aria-label={`Remove option ${i + 1}`} onClick={() => setOptions(options.filter((_, k) => k !== i))} className="text-gray-400 hover:text-red-500">
            <X size={14} />
          </button>
        </div>
      ))}
      <Button
        size="sm"
        icon={<Plus size={12} />}
        disabled={options.length >= 10}
        onClick={() => setOptions([...options, { id: `opt_${Date.now()}`, label: "", target_node_id: null }])}
      >
        Add option
      </Button>
      <p className="text-xs text-gray-400">
        Up to 3 options show as buttons (20 characters each), more as a list (24 characters). Add the other steps first, then link them here.
      </p>
    </div>
  );
}

// ─── Add node modal ────────────────────────────────────────────────────────────

function AddNodeModal({
  type, form, setForm, onAdd, onClose, nodes,
}: {
  type: string;
  form: Record<string, any>;
  setForm: (d: Record<string, any>) => void;
  onAdd: () => void;
  onClose: () => void;
  nodes: FlowNode[];
}) {
  const nt = NODE_TYPES.find((n) => n.type === type);
  return (
    <Modal open={true} onClose={onClose} title={`Add ${nt?.label}`}>
      <div className="space-y-3">
        <NodeDataEditor type={type} data={form} onChange={setForm} nodes={nodes} />
        <div className="flex justify-end gap-2 pt-2 border-t border-gray-100">
          <Button size="sm" onClick={onClose}>Cancel</Button>
          <Button size="sm" variant="primary" onClick={onAdd}>Add Node</Button>
        </div>
      </div>
    </Modal>
  );
}

// ─── Test Flow Modal ──────────────────────────────────────────────────────────

interface TestLine {
  from: "customer" | "bot" | "info";
  text: string;
}

/** A chat with the saved flow. It runs the live bot's logic but sends and saves nothing. */
function TestFlowModal({ flowId, open, onClose }: { flowId: string; open: boolean; onClose: () => void }) {
  const [message, setMessage] = useState("");
  const [lines, setLines] = useState<TestLine[]>([]);
  const [state, setState] = useState({});
  const [loading, setLoading] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);
  useEffect(() => { endRef.current?.scrollIntoView({ block: "end" }); }, [lines]);

  const send = async (e: React.FormEvent) => {
    e.preventDefault();
    const text = message.trim();
    if (!text || loading) return;
    setLoading(true);
    try {
      const { data } = await apiClient.post(`/bot/flows/${flowId}/test`, { message: text, state });
      setState(data.state);
      setMessage("");
      setLines((prev) => [
        ...prev,
        { from: "customer", text },
        ...data.responses.map((r: { content: string }) => ({ from: "bot" as const, text: r.content })),
        ...(data.handoff ? [{ from: "info" as const, text: "The bot stops here and an agent takes over." }] : []),
      ]);
    } catch (err) {
      toast.error(getApiErrorMessage(err, "Test failed."));
    } finally {
      setLoading(false);
    }
  };

  return (
    <Modal open={open} onClose={onClose} title="Test Bot Flow" width="max-w-lg">
      <div className="space-y-3">
        <div className="bg-gray-50 rounded-xl p-4 h-80 overflow-y-auto space-y-2" aria-live="polite">
          {lines.length === 0 && (
            <p className="text-sm text-gray-400 text-center pt-28">Say &quot;hi&quot; to start, as a customer would.</p>
          )}
          {lines.map((line, i) =>
            line.from === "info" ? (
              <p key={i} className="text-xs text-gray-400 text-center">{line.text}</p>
            ) : (
              <div
                key={i}
                className={cn(
                  "w-fit max-w-[80%] rounded-xl px-3 py-2 text-sm text-gray-800 whitespace-pre-wrap break-words",
                  line.from === "customer" ? "bg-green-100 ml-auto" : "bg-white border border-gray-100"
                )}
              >
                {line.text}
              </div>
            )
          )}
          <div ref={endRef} />
        </div>
        <form onSubmit={send} className="flex gap-2">
          <Input aria-label="Test message" autoFocus value={message} onChange={(e) => setMessage(e.target.value)} placeholder="Type a message, or an option number" />
          <Button type="submit" variant="primary" loading={loading} icon={<Send size={13} />}>Send</Button>
          <Button type="button" onClick={() => { setLines([]); setState({}); }}>Restart</Button>
        </form>
      </div>
    </Modal>
  );
}

// ─── Helpers ──────────────────────────────────────────────────────────────────

function buildEdges(nodes: FlowNode[]) {
  return nodes.flatMap((node) =>
    (node.type === "menu" ? node.data.options || [] : [])
      .filter((o: MenuOption) => nodes.some((n) => n.id === o.target_node_id))
      .map((o: MenuOption) => ({
        id: `edge_${node.id}_${o.id}`,
        source: node.id,
        target: o.target_node_id,
        label: o.label,
      }))
  );
}
