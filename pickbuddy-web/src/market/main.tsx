import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Sparkles, Bell, Boxes, Menu } from "lucide-react";
import { identity, Row, useData, api, go, flash, refresh, isAdmin, RoleBadge, Blank } from "./shared";
import { Offers } from "./commerce";
import { Login, Community, Account, Post, Write } from "./people";
import { Credits, HotDetail } from "./discovery";
import { Chat, GuestChat } from "./chat";
import { Desk } from "./desk";
import "./theme.css";

window.addEventListener("unhandledrejection", (e) => {
  flash(e.reason?.message || "操作未完成，请重试");
});
function App() {
  const [route, set] = useState(location.hash),
    [draft, setDraft] = useState(""),
    [message, toast] = useState(""),
    [open, menu] = useState(false);
  const me = useData<Row>("/api/me", {}, 30000);
  useEffect(() => {
    let timer = 0;
    const change = () => {
      set(location.hash);
      if (!["#login", "#ask"].includes(location.hash)) setDraft("");
      window.scrollTo(0, 0);
      menu(false);
    };
    const show = (e: Event) => {
      clearTimeout(timer);
      toast((e as CustomEvent).detail);
      timer = window.setTimeout(() => toast(""), 3400);
    };
    window.addEventListener("hashchange", change);
    window.addEventListener("toast", show);
    return () => {
      window.removeEventListener("hashchange", change);
      window.removeEventListener("toast", show);
      clearTimeout(timer);
    };
  }, []);
  const [hash, query] = route.slice(1).split("?"),
    [page, id = ""] = hash.split("/"),
    name = !page || page === "home" ? "ask" : page,
    params = new URLSearchParams(query);
  const guest = ["community", "hot", "post", "offers", "login"].includes(name);
  const tabs: Row = { ask: "选购助手", community: "社区", offers: "领券中心", credits: "决策额度与订单" };
  const active =
    (
      {
        hot: "community",
        post: "community",
        write: "community",
      } as Row
    )[name] ||
    name;
  function view() {
    if (me.online === undefined) return null;
    if (me.online && name === "ask" && !id && !query && me.guest) {
      return <GuestChat onContinue={(text) => {
        setDraft(text);
        sessionStorage.next = "#ask";
        go("login");
      }} />;
    }
    if (name === "admin") {
      if (!me.id) return <Login admin />;
      if (!isAdmin(me.kind)) return (
        <Blank>
          <h2>此账号无后台访问权限</h2>
          <a href="#home" className="button">返回首页</a>
        </Blank>
      );
    }
    if (!guest && !me.id) {
      if (!me.guest) return null;
      sessionStorage.next = route;
      return <Login />;
    }
    switch (name) {
      case "login":
        return <Login />;
      case "ask":
        if (!id && !query && draft) params.set("text", draft);
        return <Chat id={id} params={params} />;
      case "offers":
        return <Offers />;
      case "hot":
        return <HotDetail id={id}/>;
      case "credits":
        return <Credits/>;
      case "community":
        return <Community />;
      case "post":
        return <Post id={id} />;
      case "write":
        return <Write id={id} />;
      case "me":
        return <Account tab={id || "profile"} />;
      case "admin":
        return <Desk tab={id} />;
      default:
        return <Community/>;
    }
  }
  return (
    <identity.Provider value={me}>
      <header>
        <div className="wrap bar">
          <a href="#home" className="logo">
            <span>
              <Boxes size={22} />
            </span>
            PickBuddy
          </a>
          <nav className={open ? "open" : ""}>
            {Object.entries(tabs).map(([k, v]) => (
              <a key={k} className={active === k ? "active" : ""} href={"#" + k}>
                {k === "ask" && <Sparkles size={15} />}
                {v}
              </a>
            ))}
          </nav>
          <div style={{flex:1}}/>
          {me.id ? (
            <>
              {isAdmin(me.kind) && (
                <a className="admin-entry" aria-label="进入平台管理" href="#admin" title="进入平台管理">
                  <RoleBadge kind={me.kind} />
                </a>
              )}
              <a className="icon" href="#me/notices" aria-label="通知">
                <Bell size={20} />
                {!!me.unread && <sup>{me.unread}</sup>}
              </a>
              <a className="avatar" aria-label="个人中心" href="#me">
                {me.nickname.slice(0, 1)}
              </a>
            </>
          ) : (
            <a className="button primary" href="#login">
              登录
            </a>
          )}
          <button className="mobile" aria-label="菜单" onClick={() => menu(!open)}>
            <Menu size={19} />
          </button>
        </div>
      </header>
      <main className="wrap" key={route + "-" + me.id + "-" + me.kind}>
        {view()}
      </main>
      <footer className="wrap row between">
        <span>PickBuddy　·　决策套餐为模拟交易</span>
        <div className="row">
          {isAdmin(me.kind) && <a href="#admin">平台管理</a>}
          <a href="#me/tickets">帮助与反馈</a>
        </div>
      </footer>
      {message && (
        <div className="toast" role="status">
          {message}
        </div>
      )}
    </identity.Provider>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
