import { useCallback, useEffect, useMemo, useState } from "react";
import { AssetKind, AuthUser, RoleType, clearSession, getStoredSession, storeSession } from "./api";
import { Shell } from "./components/Shell";
import { ExploreTabKey, NavKey, StudioContext, StudioContextValue } from "./components/StudioContext";
import { LineageInspectorDrawer } from "./components/FoundryUI";
import { LoginPage } from "./pages/LoginPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ConnectorsPage, ConnectorTab } from "./pages/ConnectorsPage";
import { GuidePage } from "./pages/GuidePage";
import { RegistryPage } from "./pages/RegistryPage";
import { ExplorePage } from "./pages/ExplorePage";
import { JobsPage } from "./pages/JobsPage";
import { DataOwnersPage } from "./pages/DataOwnersPage";

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(() => getStoredSession()?.user ?? null);
  const [nav, setNav] = useState<NavKey>("home");
  const [connectorTab, setConnectorTab] = useState<ConnectorTab>("connections");
  const [lineage, setLineage] = useState<{ kind: AssetKind; id: string } | null>(null);
  const [focusOwner, setFocusOwner] = useState<string | null>(null);
  const [crumb, setCrumb] = useState<string | null>(null);
  const [dataVersion, setDataVersion] = useState(0);
  const [exploreTab, setExploreTab] = useState<ExploreTabKey>("assets");

  useEffect(() => {
    const sess = getStoredSession();
    if (!sess) return;
    const verify = async () => {
      try {
        const resp = await fetch("/api/v1/auth/me", { headers: { Authorization: `Bearer ${sess.token}` } });
        if (!resp.ok) {
          clearSession();
          setUser(null);
        }
      } catch {
        // ignore transient errors
      }
    };
    void verify();
  }, []);

  const switchDemoRole = async (role: RoleType) => {
    const resp = await fetch("/api/v1/auth/demo-login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role }),
    });
    if (resp.ok) {
      const data = (await resp.json()) as { access_token: string; user: AuthUser };
      storeSession(data.access_token, data.user);
      setUser(data.user);
    }
  };

  const navigate = useCallback((key: NavKey) => {
    setCrumb(null);
    setExploreTab("assets");
    setNav(key);
  }, []);

  const ctx = useMemo<StudioContextValue>(
    () => ({
      openLineage: (kind, id) => setLineage({ kind, id }),
      openOwner: (ownerId) => {
        setFocusOwner(ownerId ?? null);
        setCrumb(null);
        setNav("owners");
      },
      navigate,
      openExplore: (tab) => {
        setExploreTab(tab);
        setCrumb(null);
        setNav("explore");
      },
      setCrumb,
      dataVersion,
    }),
    [navigate, dataVersion]
  );

  if (!user) return <LoginPage onAuthenticated={(u) => setUser(u)} />;

  return (
    <StudioContext.Provider value={ctx}>
      <Shell
        user={user}
        nav={nav}
        onNav={navigate}
        crumb={crumb}
        onRole={(role) => void switchDemoRole(role)}
        onLogout={() => {
          clearSession();
          setUser(null);
          setLineage(null);
          navigate("home");
        }}
      >
        {nav === "home" && <DashboardPage actor={user} onNav={navigate} />}
        {nav === "guide" && (
          <GuidePage
            actor={user}
            onOpenConnectors={(tab) => {
              setConnectorTab(tab);
              navigate("connectors");
            }}
            onOpenJobs={() => navigate("jobs")}
          />
        )}
        {nav === "connectors" && <ConnectorsPage actor={user} initialTab={connectorTab} />}
        {nav === "owners" && <DataOwnersPage actor={user} focusOwnerId={focusOwner} onFocusConsumed={() => setFocusOwner(null)} />}
        {nav === "keywords" && <RegistryPage actor={user} />}
        {nav === "explore" && <ExplorePage actor={user} initialTab={exploreTab} />}
        {nav === "jobs" && <JobsPage actor={user} />}
      </Shell>
      {lineage && (
        <LineageInspectorDrawer
          actor={user}
          kind={lineage.kind}
          assetId={lineage.id}
          onClose={() => setLineage(null)}
          onChanged={() => setDataVersion((v) => v + 1)}
        />
      )}
    </StudioContext.Provider>
  );
}
