import { useEffect, useState } from "react";
import { AuthUser, RoleType, clearSession, getStoredSession, storeSession } from "./api";
import { NavKey, Shell } from "./components/Shell";
import { LoginPage } from "./pages/LoginPage";
import { DashboardPage } from "./pages/DashboardPage";
import { ConnectorsPage, ConnectorTab } from "./pages/ConnectorsPage";
import { GuidePage } from "./pages/GuidePage";
import { RegistryPage } from "./pages/RegistryPage";
import { ExplorePage } from "./pages/ExplorePage";
import { JobsPage } from "./pages/JobsPage";

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(() => getStoredSession()?.user ?? null);
  const [nav, setNav] = useState<NavKey>("home");
  const [connectorTab, setConnectorTab] = useState<ConnectorTab>("connections");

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

  if (!user) return <LoginPage onAuthenticated={(u) => setUser(u)} />;

  return (
    <Shell
      user={user}
      nav={nav}
      onNav={setNav}
      onRole={(role) => void switchDemoRole(role)}
      onLogout={() => {
        clearSession();
        setUser(null);
        setNav("home");
      }}
    >
      {nav === "home" && <DashboardPage actor={user} onNav={setNav} />}
      {nav === "guide" && (
        <GuidePage
          actor={user}
          onOpenConnectors={(tab) => {
            setConnectorTab(tab);
            setNav("connectors");
          }}
          onOpenJobs={() => setNav("jobs")}
        />
      )}
      {nav === "connectors" && <ConnectorsPage actor={user} initialTab={connectorTab} />}
      {nav === "keywords" && <RegistryPage actor={user} />}
      {nav === "explore" && <ExplorePage actor={user} />}
      {nav === "jobs" && <JobsPage actor={user} />}
    </Shell>
  );
}
