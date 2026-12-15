import { useQuery } from "@tanstack/react-query";

import { fetchHealth } from "../api/client";

export function ApiStatus() {
  const { data, isError, isPending } = useQuery({
    queryKey: ["health"],
    queryFn: fetchHealth,
    refetchInterval: 30000,
  });

  if (isPending || isError) {
    return <span className="badge bg-rose-950 text-rose-300">API offline</span>;
  }

  return (
    <span className="badge bg-emerald-950 text-emerald-300">
      API {data.status} / {data.env}
    </span>
  );
}
