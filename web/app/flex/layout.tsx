import type { Metadata } from "next";
import type { ReactNode } from "react";
import { pageSocialMetadata } from "../lib/page-social-metadata";

export const metadata: Metadata = {
  title: "Flex Markets",
  description: "A clear view of Flex lending markets on Ethereum.",
  ...pageSocialMetadata("flex"),
};

export default function FlexLayout({ children }: { children: ReactNode }) {
  return children;
}
