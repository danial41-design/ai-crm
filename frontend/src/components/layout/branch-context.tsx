"use client";

import { createContext, useContext } from "react";

export type OrganizationBranch = { id: string; name: string };

type BranchValue = {
  branches: OrganizationBranch[];
  selectedBranchId: string;
  setSelectedBranchId: (branchId: string) => void;
};

export const BranchContext = createContext<BranchValue>({
  branches: [],
  selectedBranchId: "",
  setSelectedBranchId: () => {},
});

export function useOrganizationBranch(): BranchValue {
  return useContext(BranchContext);
}
