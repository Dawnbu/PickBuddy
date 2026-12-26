import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Sparkles, ShoppingBag, Search, Bell, Boxes, Menu } from "lucide-react";
import { identity, Row, useData, api, go, flash, refresh, isAdmin, RoleBadge, Blank } from "./shared";
import { Browse, Item, Shops } from "./browse";
import { Offers, Orders, Cart } from "./commerce";
import { Login, Community, Account, Post, Write } from "./people";
import { Credits, HotDetail } from "./discovery";
import { Chat } from "./chat";
import { Desk } from "./desk";
import "./theme.css";

window.addEventListener("unhandledrejection", (e) => {
  flash(e.reason?.message || "操作未完成，请重试");
});
function App() {
  const [route, set] = useState(location.hash),
    [message, toast] = useState(""),
    [open, menu] = useState(false);
  const me = useData<Row>("/api/me", {}, 30000),
    cart = useData(me.id && !me.online ? "/api/cart/items" : "");
  useEffect(() => {
    let timer = 0;
    const change = () => {
      set(location.hash);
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
    [name = "home", id = ""] = hash.split("/"),
    params = new URLSearchParams(query);
  const guest = ["", "home", "item", "shop", "shops", "community", "hot", "post", "offers", "login"].includes(name);
  const tabs: Row = me.online ? { ask: "选购助手", community: "社区", offers: "领券中心", credits: "决策额度与订单" } : { home: "商城", ask: "选购助手", community: "社区", offers: "领券中心", orders: "订单" };
  const active =
    (
      {
        item: "home",
        shop: "home",
        shops: "home",
        order: "orders",
        hot: "community",
        post: "community",
        write: "community",
      } as Row
    )[name] ||
    (me.online && (!name || name==="home") ? "community" : name || "home");
  function view() {
    if (me.online === undefined) return null;
    if (me.online && ["item", "shops", "shop", "cart", "orders", "order", "merchant"].includes(name)) return <Community />;
    if (me.online && name === "me" && id === "tracking" && me.id) return <Account />;
    if (!me.online && ["credits", "hot"].includes(name)) return <Browse q="" />;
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
      case "item":
        return <Item id={id} />;
      case "shop":
        return <Browse shop={+id} />;
      case "shops":
        return <Shops />;
      case "login":
        return <Login />;
      case "ask":
        return <Chat id={id} params={params} />;
      case "offers":
        return <Offers />;
      case "cart":
        return <Cart />;
      case "orders":
      case "order":
        return <Orders id={id} />;
      case "hot":
        return <HotDetail id={id}/>;
      case "credits":
        return <Credits/>;
      case "community":
        return <Community />;
      case "post":
        return <Post id={id} />;
      case "write":
        return <Write id={id} params={params} />;
      case "me":
        return <Account tab={id || "profile"} />;
      case "admin":
      case "merchant":
        return <Desk tab={id} admin={name === "admin"} />;
      default:
        if (me.online) return <Community/>;
        return <Browse q={params.get("q") || ""} />;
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
          {me.online ? <div style={{flex:1}}/> : <><form
            className="search"
            onSubmit={(e) => {
              e.preventDefault();
              go("home?q=" + encodeURIComponent(String(new FormData(e.currentTarget).get("q"))));
            }}
          >
            <Search size={18} />
            <input aria-label="搜索商品" placeholder="搜商品、作者、品牌" name="q" />
          </form>
          <a className="icon" aria-label="购物车" href="#cart">
            <ShoppingBag size={21} />
            {cart.length > 0 && <sup>{cart.length}</sup>}
          </a></>}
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
        <span>PickBuddy　·　{me.online ? "商品价格以原站为准 / 决策套餐为模拟交易" : "站内示例价格 / 商品示意图 / 模拟交易"}</span>
        <div className="row">
          {!me.online && <a href="#merchant">商家中心</a>}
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
