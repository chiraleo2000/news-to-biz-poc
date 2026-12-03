import { createContext, useContext } from "react";
import type { AssetKind } from "../api";

export type NavKey = "home" | "guide" | "connectors" | "owners" | "keywords" | "explore" | "jobs";

export type ExploreTabKey = "assets" | "graph" | "trends" | "signals" | "knowledge";

export interface StudioContextValue {
  /** Open the global Lineage Inspector drawer for an online raw record or an on-prem internal record. */
  openLineage: (kind: AssetKind, id: string) => void;
  /** Navigate to the Data Owners studio, optionally focusing one owner (opens its workbench). */
  openOwner: (ownerId?: string) => void;
  navigate: (key: NavKey) => void;
  /** Open the Explore studio on a specific tab. */
  openExplore: (tab: ExploreTabKey) => void;
  /** Lets a page contribute the last breadcrumb segment (e.g. the active tab). */
  setCrumb: (label: string | null) => void;
  /** Bumps whenever the lineage drawer mutated data, so panels may refetch. */
  dataVersion: number;
}

const noop = () => undefined;

export const StudioContext = createContext<StudioContextValue>({
  openLineage: noop,
  openOwner: noop,
  navigate: noop,
  openExplore: noop,
  setCrumb: noop,
  dataVersion: 0,
});

export const useStudio = (): StudioContextValue => useContext(StudioContext);
