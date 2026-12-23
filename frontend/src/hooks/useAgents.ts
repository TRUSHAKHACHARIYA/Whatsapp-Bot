import { useQuery } from "@tanstack/react-query";
import { chatApi } from "@/services/api";

export interface Agent {
  id: string;
  name: string;
  role: string;
  is_online: boolean;
}

/** Teammates a conversation or lead can be assigned to. */
export function useAgents() {
  return useQuery<Agent[]>({
    queryKey: ["agents"],
    queryFn: () => chatApi.agents().then((r) => r.data),
  });
}
