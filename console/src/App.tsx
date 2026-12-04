import { useCallback, useEffect, useState } from "react";
import { AuthUser, clearSession, getStoredSession } from "./api";
import { Layout, NAV, View } from "./desk/Layout";
import { Toast } from "./desk/ui";
import { desk } from "./desk/api";
import { HomePage } from "./desk/pages/Home";
import { NewsFilters, NewsPage } from "./desk/pages/News";
import { TopicsPage } from "./desk/pages/Topics";
import { AddNewsPage } from "./desk/pages/AddNews";
import { ReviewPage } from "./desk/pages/Review";
import { SourcesPage } from "./desk/pages/Sources";
import { AiQualityPage } from "./desk/pages/AiQuality";
import { LoginPage } from "./pages/LoginPage";

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(() => getStoredSession()?.user ?? null);
  const [view, setView] = useState<View>("home");
  const [filters, setFilters] = useState<NewsFilters>({});
  const [filterKey, setFilterKey] = useState(0);
  const [toast, setToast] = useState<string | null>(null);
  const [waiting, setWaiting] = useState(0);

  useEffect(() => {
    const sess = getStoredSession();
    if (!sess) return;
    fetch("/api/v1/auth/me", { headers: { Authorization: `Bearer ${sess.token}` } })
      .then((r) => {
        if (!r.ok) {
          clearSession();
          setUser(null);
        }
      })
      .catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!user || (user.role !== "reviewer" && user.role !== "admin")) return;
    desk.overview(user).then((o) => setWaiting(o.waiting_review)).catch(() => undefined);
  }, [user, view]);

  const go = useCallback(
    (v: View, opts?: NewsFilters) => {
      if (!user) return;
      const allowed = NAV.find((n) => n.key === v)?.roles.includes(user.role);
      setFilters(opts || {});
      setFilterKey((k) => k + 1);
      setView(allowed ? v : "home");
      window.scrollTo(0, 0);
    },
    [user]
  );
  const onToast = useCallback((t: string) => setToast(t), []);

  if (!user) return <LoginPage onAuthenticated={(u) => { setUser(u); setView("home"); }} />;

  return (
    <Layout
      user={user}
      view={view}
      onView={(v) => go(v)}
      badges={{ review: waiting }}
      onLogout={() => {
        clearSession();
        setUser(null);
      }}
    >
      {view === "home" && <HomePage user={user} onView={go} onToast={onToast} />}
      {view === "news" && <NewsPage key={filterKey} user={user} initial={filters} onToast={onToast} />}
      {view === "topics" && <TopicsPage user={user} onView={go} onToast={onToast} />}
      {view === "add" && <AddNewsPage user={user} onToast={onToast} onOpenNews={() => go("news", { source: "manual" })} />}
      {view === "review" && <ReviewPage user={user} onToast={onToast} onCount={setWaiting} />}
      {view === "sources" && <SourcesPage user={user} onToast={onToast} />}
      {view === "ai" && <AiQualityPage user={user} onToast={onToast} />}
      <Toast text={toast} onDone={() => setToast(null)} />
    </Layout>
  );
}
