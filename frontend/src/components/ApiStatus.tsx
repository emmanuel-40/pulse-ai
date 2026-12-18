import { useQuery } from "@tanstack/react-query";

import { fetchHealth } from "../api/client";

export function ApiStatus() {
  const { isError, isPending } = useQuery({
    queryKey: ["health"],
    queryFn: fetchHealth,
    refetchInterval: 30000,
  });

  const online = !isPending && !isError;

  return (
    <span
      className={`badge shrink-0 ${
        online ? "bg-emerald-500/10 text-emerald-200" : "bg-rose-500/10 text-rose-200"
      }`}
      title={online ? "Services connected" : "Services unreachable"}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${online ? "bg-emerald-300" : "bg-rose-300"}`} />
      <span className="hidden sm:inline">{online ? "Online" : "Offline"}</span>
    </span>
  );
}
