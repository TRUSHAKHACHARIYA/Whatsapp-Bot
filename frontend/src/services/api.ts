import axios, { AxiosInstance } from "axios";

export const MOCK_API = process.env.NEXT_PUBLIC_MOCK_API === "true";
const BASE_URL = MOCK_API
  ? "/api"
  : process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api";

// ─── Axios Instance ────────────────────────────────────────────────────────────

export const apiClient: AxiosInstance = axios.create({
  baseURL: BASE_URL,
  timeout: 30000,
});

/** Address of the live inbox socket, on the same server as the API. */
export function inboxSocketUrl(tenantId: string): string {
  const base = new URL(BASE_URL, window.location.origin);
  const token = localStorage.getItem("access_token") || "";
  const protocol = base.protocol === "https:" ? "wss" : "ws";
  return `${protocol}://${base.host}${base.pathname}/chat/ws/${tenantId}?token=${encodeURIComponent(token)}`;
}

// ─── Auth interceptors ────────────────────────────────────────────────────────

apiClient.interceptors.request.use((config) => {
  const token = localStorage.getItem("access_token");
  if (token) {
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const original = error.config;
    // A 401 from /auth/* means wrong credentials, not an expired session.
    const expired = error.response?.status === 401 && !original.url?.startsWith("/auth/");
    if (expired && !original._retry) {
      original._retry = true;
      try {
        const refreshToken = localStorage.getItem("refresh_token");
        if (!refreshToken) throw new Error("No refresh token");

        const { data } = await axios.post(`${BASE_URL}/auth/refresh`, {
          refresh_token: refreshToken,
        });
        localStorage.setItem("access_token", data.access_token);
        localStorage.setItem("refresh_token", data.refresh_token);
        original.headers.Authorization = `Bearer ${data.access_token}`;
        return apiClient(original);
      } catch {
        localStorage.clear();
        window.location.href = "/login";
      }
    }
    return Promise.reject(error);
  }
);

// ─── Auth ─────────────────────────────────────────────────────────────────────

export const authApi = {
  signup: (data: {
    company_name: string;
    owner_name: string;
    owner_email: string;
    password: string;
  }) => apiClient.post("/auth/signup", data),

  login: (data: { email: string; password: string; tenant_slug: string }) =>
    apiClient.post("/auth/login", data),

  refresh: (refresh_token: string) =>
    apiClient.post("/auth/refresh", { refresh_token }),

  requestPasswordReset: (email: string, tenant_slug: string) =>
    apiClient.post("/auth/password-reset/request", { email, tenant_slug }),

  confirmPasswordReset: (token: string, new_password: string) =>
    apiClient.post("/auth/password-reset/confirm", { token, new_password }),
};

// ─── Leads ────────────────────────────────────────────────────────────────────

export const leadsApi = {
  list: (params?: { stage?: string; search?: string; contact_id?: string; skip?: number; limit?: number }) =>
    apiClient.get("/leads/", { params }),

  stats: () => apiClient.get("/leads/stats"),

  create: (data: {
    contact_id: string;
    stage?: string;
    source?: string;
    notes?: string;
    value?: number | null;
    assigned_agent_id?: string | null;
  }) => apiClient.post("/leads/", data),

  update: (id: string, data: { stage?: string; notes?: string; value?: number | null; assigned_agent_id?: string | null }) =>
    apiClient.patch(`/leads/${id}`, data),

  delete: (id: string) => apiClient.delete(`/leads/${id}`),
};

// ─── Contacts ─────────────────────────────────────────────────────────────────

export interface Contact {
  id: string;
  phone: string;
  name: string | null;
  email: string | null;
  city: string | null;
  tags: string[];
  source: string | null;
  opted_out: boolean;
  created_at: string;
}

export const contactsApi = {
  list: (params?: { search?: string; tag?: string; opted_out?: boolean; skip?: number; limit?: number }) =>
    apiClient.get<{ total: number; contacts: Contact[] }>("/contacts/", { params }),

  tags: () => apiClient.get<string[]>("/contacts/tags"),

  create: (data: Partial<Contact> & { phone: string }) =>
    apiClient.post<{ id: string; phone: string }>("/contacts/", data),

  update: (id: string, data: Partial<Contact>) => apiClient.patch(`/contacts/${id}`, data),

  delete: (id: string) => apiClient.delete(`/contacts/${id}`),

  importCsv: (file: File) => {
    const body = new FormData();
    body.append("file", file);
    return apiClient.post<{ created: number; skipped: number; errors: string[] }>("/contacts/import/csv", body, {
      timeout: 120_000,
    });
  },
};

// ─── Chat ─────────────────────────────────────────────────────────────────────

export const chatApi = {
  conversations: (params?: { status?: string; assigned_to_me?: boolean; unread_only?: boolean; search?: string; limit?: number }) =>
    apiClient.get("/chat/conversations", { params }),

  agents: () => apiClient.get("/chat/agents"),

  assign: (id: string, agent_id: string | null) =>
    apiClient.patch(`/chat/conversations/${id}/assign`, { agent_id }),

  sendMedia: (id: string, file: File, caption: string) => {
    const body = new FormData();
    body.append("file", file);
    body.append("caption", caption);
    return apiClient.post(`/chat/conversations/${id}/media`, body, { timeout: 120_000 });
  },

  media: (messageId: string) =>
    apiClient.get<Blob>(`/chat/messages/${messageId}/media`, { responseType: "blob" }),
};

// ─── Campaigns ────────────────────────────────────────────────────────────────

export interface AudienceFilter {
  tags: string[];
  lead_stages: string[];
}

export const campaignsApi = {
  list: (status?: string) => apiClient.get("/campaigns/", { params: { status } }),

  create: (data: {
    name: string;
    template_name: string;
    template_language?: string;
    template_variables?: string[];
    audience_filter?: AudienceFilter;
    scheduled_at?: string;
  }) => apiClient.post("/campaigns/", data),

  update: (id: string, data: object) => apiClient.patch(`/campaigns/${id}`, data),

  send: (id: string) => apiClient.post(`/campaigns/${id}/send`),

  unschedule: (id: string) => apiClient.post(`/campaigns/${id}/unschedule`),

  previewAudience: (filter: AudienceFilter) =>
    apiClient.post<{ count: number }>("/campaigns/audience-preview", filter),

  delete: (id: string) => apiClient.delete(`/campaigns/${id}`),
};

// ─── Analytics ────────────────────────────────────────────────────────────────

export const analyticsApi = {
  dashboard: (days = 30) => apiClient.get("/analytics/dashboard", { params: { days } }),
  timeseries: (days = 7) => apiClient.get("/analytics/timeseries", { params: { days } }),
  agentPerformance: (days = 30) =>
    apiClient.get("/analytics/agent-performance", { params: { days } }),
  faqPerformance: () => apiClient.get("/analytics/faq-performance"),
};

// ─── WhatsApp ─────────────────────────────────────────────────────────────────

export const whatsappApi = {
  listAccounts: () => apiClient.get("/whatsapp/accounts"),
  createAccount: (data: {
    phone_number: string;
    phone_number_id: string;
    waba_id: string;
    access_token: string;
    display_name?: string;
  }) => apiClient.post("/whatsapp/accounts", data),
};
