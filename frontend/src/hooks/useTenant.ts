import { useQuery } from "@tanstack/react-query";
import { apiClient, MOCK_API } from "@/services/api";
import { useAuthStore } from "@/store/auth.store";

export interface Tenant {
  id: string;
  name: string;
  slug: string;
  logo_url: string | null;
  primary_color: string | null;
  custom_domain: string | null;
  email_from_name: string | null;
  email_from_address: string | null;
}

export function useTenant() {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  return useQuery<Tenant>({
    queryKey: ["tenant-profile"],
    queryFn: () => apiClient.get("/tenants/me").then((r) => r.data),
    enabled: isAuthenticated && !MOCK_API,
    staleTime: 5 * 60_000,
  });
}
