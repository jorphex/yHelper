"use client";

import { QueryClientProvider } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { queryClient } from "./lib/query-client";

export function Providers({ children }: { children: React.ReactNode }) {
  const router = useRouter();

  useEffect(() => {
    const idle = window.setTimeout(() => {
      for (const href of ["/", "/markets", "/reports", "/styfi"]) router.prefetch(href);
    }, 250);

    return () => window.clearTimeout(idle);
  }, [router]);

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
