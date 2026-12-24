"use client";

import { FormEvent, useEffect, useState } from "react";
import {
  apiRequest,
  CartData,
  ChatTurn,
  DietType,
  OrderData,
  PreviewData,
  ToolCallTrace,
  UserProfile,
} from "@/lib/api";

const CITIES = ["Bengaluru", "Chennai", "Delhi", "Hyderabad", "Mumbai", "Pune"];
const ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];
const ORDER_STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const TOKEN_KEY = "twiggy_genie_token";

function renderInline(text: string) {
  const parts = text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`|\*[^*\n]+\*)/g);
  return parts.map((part, i) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={i}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code key={i} className="inline-code">
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("*") && part.endsWith("*") && part.length > 2) {
      return <em key={i}>{part.slice(1, -1)}</em>;
    }
    return <span key={i}>{part.replaceAll("**", "")}</span>;
  });
}

function summarizeToolCall(tc: ToolCallTrace): { label: string; reason?: string } {
  const res = tc.result || {};
  const args = tc.args || {};
  const errMessage =
    tc.status !== "ok" && typeof res.message === "string" ? res.message : undefined;

  switch (tc.tool) {
    case "search_restaurants": {
      if (tc.status !== "ok") return { label: "Couldn't search restaurants", reason: errMessage };
      const count = typeof res.count === "number" ? res.count : undefined;
      return {
        label: count !== undefined ? `Searched restaurants (${count} found)` : "Searched restaurants",
      };
    }
    case "get_menu": {
      const rest = res.restaurant as { name?: string } | undefined;
      const target = rest?.name || (typeof args.restaurant_id === "string" ? args.restaurant_id : "restaurant");
      if (tc.status !== "ok") return { label: `Couldn't open menu for ${target}`, reason: errMessage };
      return { label: `Checked menu for ${target}` };
    }
    case "add_to_cart": {
      const items = Array.isArray(res.items) ? (res.items as { dish_id?: string; name?: string }[]) : [];
      const dishId = typeof args.dish_id === "string" ? args.dish_id : "";
      const matched = items.find((item) => item.dish_id === dishId);
      const dishName = matched?.name || dishId || "item";
      if (tc.status !== "ok") {
        return { label: `Couldn't add ${dishName} to cart`, reason: errMessage };
      }
      return { label: `Added ${dishName} to cart` };
    }
    case "view_cart": {
      if (tc.status !== "ok") return { label: "Couldn't check cart", reason: errMessage };
      const count = typeof res.item_count === "number" ? res.item_count : 0;
      return { label: `Checked cart (${count} ${count === 1 ? "item" : "items"})` };
    }
    case "preview_order": {
      if (tc.status !== "ok") return { label: "Couldn't prepare order preview", reason: errMessage };
      const total = typeof res.total_amount === "number" ? ` (₹${res.total_amount})` : "";
      return { label: `Prepared order preview${total}` };
    }
    case "place_order": {
      if (tc.status === "blocked") {
        return { label: "Blocked placing order", reason: errMessage || "Waiting for your confirmation" };
      }
      if (tc.status !== "ok") return { label: "Couldn't place order", reason: errMessage };
      const orderId = typeof res.id === "string" ? ` #${res.id}` : "";
      return { label: `Placed order${orderId}` };
    }
    case "track_order": {
      if (tc.status !== "ok") return { label: "Couldn't track order", reason: errMessage };
      const status = typeof res.status === "string" ? res.status.replaceAll("_", " ") : "";
      return { label: status ? `Checked order status (${status})` : "Checked order status" };
    }
    case "cancel_order": {
      if (tc.status !== "ok") return { label: "Couldn't cancel order", reason: errMessage };
      const orderId = typeof res.id === "string" ? ` #${res.id}` : "";
      return { label: `Cancelled order${orderId}` };
    }
    default:
      return { label: tc.tool.replaceAll("_", " "), reason: errMessage };
  }
}

function FormattedMessage({ text }: { text: string }) {
  const lines = text.split("\n");
  const blocks: React.ReactNode[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i].trimEnd();

    if (/^\s*[-*•]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*[-*•]\s+/, ""));
        i++;
      }
      blocks.push(
        <ul className="md-list" key={`ul-${i}`}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ul>
      );
      continue;
    }

    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+[.)]\s+/, ""));
        i++;
      }
      blocks.push(
        <ol className="md-list" key={`ol-${i}`}>
          {items.map((item, idx) => (
            <li key={idx}>{renderInline(item)}</li>
          ))}
        </ol>
      );
      continue;
    }

    if (/^#{1,3}\s+/.test(line)) {
      blocks.push(
        <p className="md-heading" key={`h-${i}`}>
          {renderInline(line.replace(/^#{1,3}\s+/, ""))}
        </p>
      );
      i++;
      continue;
    }

    if (line.trim() === "") {
      blocks.push(<div className="md-spacer" key={`sp-${i}`} />);
    } else {
      blocks.push(
        <p className="md-para" key={`p-${i}`}>
          {renderInline(line)}
        </p>
      );
    }
    i++;
  }

  return <div>{blocks}</div>;
}

export default function HomePage() {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<UserProfile | null>(null);
  const [booting, setBooting] = useState(true);

  // Auth form state
  const [mode, setMode] = useState<"login" | "signup">("signup");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [address, setAddress] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState("500");
  const [authError, setAuthError] = useState("");
  const [authLoading, setAuthLoading] = useState(false);

  // Chat + cart + order state
  const [messages, setMessages] = useState<ChatTurn[]>([
    {
      role: "assistant",
      content:
        "Hi! I'm Genie. Tell me what you're craving (for example: \"spicy veg under ₹300 that arrives in 30 mins\"). I'll always show a preview and wait for your \"yes\" before placing an order.",
    },
  ]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [chatError, setChatError] = useState("");
  const [cart, setCart] = useState<CartData | null>(null);
  const [busyDishId, setBusyDishId] = useState<string | null>(null);
  const [clearingCart, setClearingCart] = useState(false);
  const [pendingPreview, setPendingPreview] = useState<PreviewData | null>(null);
  const [activeOrder, setActiveOrder] = useState<OrderData | null>(null);

  // Edit profile modal state
  const [editOpen, setEditOpen] = useState(false);
  const [editName, setEditName] = useState("");
  const [editCity, setEditCity] = useState("Bengaluru");
  const [editAddress, setEditAddress] = useState("");
  const [editDiet, setEditDiet] = useState<DietType>("veg");
  const [editAllergens, setEditAllergens] = useState<string[]>([]);
  const [editBudget, setEditBudget] = useState("500");
  const [editSaving, setEditSaving] = useState(false);
  const [editError, setEditError] = useState("");
  const [profileNotice, setProfileNotice] = useState("");

  useEffect(() => {
    const saved = localStorage.getItem(TOKEN_KEY);
    if (!saved) {
      setBooting(false);
      return;
    }
    (async () => {
      try {
        const profile = await apiRequest<UserProfile>("/api/profile", {}, saved);
        setToken(saved);
        setUser(profile);
        await refreshSidePanel(saved);
      } catch {
        localStorage.removeItem(TOKEN_KEY);
      } finally {
        setBooting(false);
      }
    })();
  }, []);

  async function refreshSidePanel(tok: string) {
    const [cartRes, ordersRes] = await Promise.all([
      apiRequest<CartData>("/api/cart", {}, tok),
      apiRequest<{ count: number; orders: OrderData[] }>("/api/orders", {}, tok),
    ]);
    setCart(cartRes);
    if (ordersRes.orders.length > 0) {
      setActiveOrder(ordersRes.orders[0]);
    }
  }

  function toggleAllergen(item: string) {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((x) => x !== item) : [...prev, item]
    );
  }

  async function handleAuth(e: FormEvent) {
    e.preventDefault();
    setAuthError("");
    setAuthLoading(true);
    try {
      const path = mode === "signup" ? "/api/auth/signup" : "/api/auth/login";
      const body =
        mode === "signup"
          ? {
              email,
              password,
              name: name || "Twiggy User",
              city,
              address: address.trim() || null,
              diet,
              allergens,
              budget: Number(budget) || 500,
            }
          : { email, password };

      const res = await apiRequest<{ token: string; user: UserProfile }>(path, {
        method: "POST",
        body: JSON.stringify(body),
      });
      localStorage.setItem(TOKEN_KEY, res.token);
      setToken(res.token);
      setUser(res.user);
      setPendingPreview(null);
      await refreshSidePanel(res.token);
    } catch (err) {
      setAuthError(err instanceof Error ? err.message : "Could not sign in.");
    } finally {
      setAuthLoading(false);
    }
  }

  function openEditProfile() {
    if (!user) return;
    setEditName(user.name);
    setEditCity(user.city);
    setEditAddress(user.address || "");
    setEditDiet(user.diet);
    setEditAllergens([...user.allergens]);
    setEditBudget(String(user.budget));
    setEditError("");
    setProfileNotice("");
    setEditOpen(true);
  }

  function toggleEditAllergen(item: string) {
    setEditAllergens((prev) =>
      prev.includes(item) ? prev.filter((x) => x !== item) : [...prev, item]
    );
  }

  async function handleSaveProfile(e: FormEvent) {
    e.preventDefault();
    if (!token) return;
    setEditError("");
    setEditSaving(true);
    try {
      const updatedUser = await apiRequest<UserProfile>(
        "/api/profile",
        {
          method: "PATCH",
          body: JSON.stringify({
            name: editName.trim() || "Twiggy User",
            city: editCity,
            address: editAddress.trim() || null,
            diet: editDiet,
            allergens: editAllergens,
            budget: Number(editBudget) || 0,
          }),
        },
        token
      );
      setUser(updatedUser);
      // Cancel any pending order preview whenever profile changes.
      setPendingPreview(null);
      // Re-check cart against the updated diet/allergens.
      const freshCart = await apiRequest<CartData>("/api/cart", {}, token);
      setCart(freshCart);
      setEditOpen(false);

      if (freshCart.safety_issues.length > 0) {
        const count = new Set(freshCart.safety_issues.map((s) => s.dish_id)).size;
        setProfileNotice(
          `Profile saved. ${count} item${count === 1 ? "" : "s"} in your cart no longer match your profile — marked below so you can remove ${count === 1 ? "it" : "them"}.`
        );
      } else {
        setProfileNotice("Profile saved.");
      }
    } catch (err) {
      setEditError(err instanceof Error ? err.message : "Could not save profile.");
    } finally {
      setEditSaving(false);
    }
  }

  async function handleLogout() {
    if (token) {
      try {
        await apiRequest("/api/auth/logout", { method: "POST" }, token);
      } catch {
        // Ignore logout network failures on client cleanup.
      }
    }
    localStorage.removeItem(TOKEN_KEY);
    setToken(null);
    setUser(null);
    setCart(null);
    setPendingPreview(null);
    setActiveOrder(null);
    setMessages([
      {
        role: "assistant",
        content:
          "Hi! I'm Genie. Tell me what you're craving, and I'll always preview your cart and wait for your \"yes\" before placing an order.",
      },
    ]);
  }

  async function sendChatText(text: string) {
    if (!token || !text.trim() || sending) return;
    setChatError("");
    const userMsg: ChatTurn = { role: "user", content: text.trim() };
    const nextHistory = [...messages, userMsg];
    setMessages(nextHistory);
    setInput("");
    setSending(true);
    try {
      const payload = {
        messages: nextHistory.map((m) => ({ role: m.role, content: m.content })),
        pending_preview: pendingPreview,
      };
      const res = await apiRequest<{
        reply: string;
        tool_calls: ToolCallTrace[];
        cart: CartData;
        pending_preview: PreviewData | null;
        order: OrderData | null;
      }>(
        "/api/chat",
        {
          method: "POST",
          body: JSON.stringify(payload),
        },
        token
      );
      setMessages((prev) => [
        ...prev,
        { role: "assistant", content: res.reply, tool_calls: res.tool_calls },
      ]);
      setCart(res.cart);
      setPendingPreview(res.pending_preview);
      if (res.order) {
        setActiveOrder(res.order);
      }
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Chat request failed.");
    } finally {
      setSending(false);
    }
  }

  async function handleCartQty(dishId: string, quantity: number) {
    if (!token || !cart || busyDishId || clearingCart) return;
    setChatError("");
    const prevCart = cart;
    const prevPreview = pendingPreview;

    // Optimistic UI update: reflect the change immediately.
    const nextItems =
      quantity <= 0
        ? cart.items.filter((it) => it.dish_id !== dishId)
        : cart.items.map((it) =>
            it.dish_id === dishId
              ? { ...it, quantity, line_total: it.unit_price * quantity }
              : it
          );
    const nextTotal = nextItems.reduce((sum, it) => sum + it.line_total, 0);
    const nextCount = nextItems.reduce((sum, it) => sum + it.quantity, 0);
    setCart(
      nextItems.length === 0
        ? {
            restaurant: null,
            items: [],
            item_count: 0,
            total_amount: 0,
            eta_minutes: null,
            distance_km: null,
            budget: cart.budget,
            budget_exceeded: false,
            requires_high_value_confirm: false,
            safety_issues: [],
          }
        : {
            ...cart,
            items: nextItems,
            item_count: nextCount,
            total_amount: nextTotal,
            budget_exceeded: nextTotal > cart.budget,
            requires_high_value_confirm: nextTotal > 2000,
          }
    );
    setPendingPreview(null);
    setBusyDishId(dishId);

    try {
      const updated = await apiRequest<CartData>(
        `/api/cart/items/${dishId}`,
        { method: "PATCH", body: JSON.stringify({ quantity }) },
        token
      );
      setCart(updated);
    } catch (err) {
      // Undo immediately if the server refuses.
      setCart(prevCart);
      setPendingPreview(prevPreview);
      setChatError(err instanceof Error ? err.message : "Could not update cart.");
    } finally {
      setBusyDishId(null);
    }
  }

  async function handleClearCart() {
    if (!token || !cart || clearingCart || busyDishId) return;
    setChatError("");
    const prevCart = cart;
    const prevPreview = pendingPreview;

    // Optimistic UI update: clear immediately.
    setCart({
      restaurant: null,
      items: [],
      item_count: 0,
      total_amount: 0,
      eta_minutes: null,
      distance_km: null,
      budget: cart.budget,
      budget_exceeded: false,
      requires_high_value_confirm: false,
      safety_issues: [],
    });
    setPendingPreview(null);
    setClearingCart(true);

    try {
      const updated = await apiRequest<CartData>("/api/cart", { method: "DELETE" }, token);
      setCart(updated);
    } catch (err) {
      // Undo immediately if the server refuses.
      setCart(prevCart);
      setPendingPreview(prevPreview);
      setChatError(err instanceof Error ? err.message : "Could not clear cart.");
    } finally {
      setClearingCart(false);
    }
  }

  async function handleOrderAction(action: "refresh" | "advance" | "cancel") {
    if (!token || !activeOrder) return;
    try {
      const path =
        action === "refresh"
          ? `/api/orders/${activeOrder.id}`
          : `/api/orders/${activeOrder.id}/${action}`;
      const updated = await apiRequest<OrderData>(
        path,
        { method: action === "refresh" ? "GET" : "POST" },
        token
      );
      setActiveOrder(updated);
    } catch (err) {
      setChatError(err instanceof Error ? err.message : "Could not update order.");
    }
  }

  if (booting) {
    return (
      <main className="auth-shell">
        <div className="muted">Loading Twiggy Genie...</div>
      </main>
    );
  }

  if (!user || !token) {
    return (
      <main className="auth-shell">
        <div className="auth-card">
          <div className="brand">
            <span className="brand-dot" />
            <span>Twiggy Genie</span>
          </div>
          <p className="subtitle">Order food safely using AI + MCP tools.</p>

          <div className="tabs">
            <button
              type="button"
              className={`tab-btn ${mode === "signup" ? "active" : ""}`}
              onClick={() => setMode("signup")}
            >
              Sign Up
            </button>
            <button
              type="button"
              className={`tab-btn ${mode === "login" ? "active" : ""}`}
              onClick={() => setMode("login")}
            >
              Log In
            </button>
          </div>

          <form onSubmit={handleAuth}>
            {mode === "signup" && (
              <div className="field">
                <label htmlFor="name">Name</label>
                <input
                  id="name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Asha"
                />
              </div>
            )}
            <div className="field">
              <label htmlFor="email">Email</label>
              <input
                id="email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
              />
            </div>
            <div className="field">
              <label htmlFor="password">Password</label>
              <input
                id="password"
                type="password"
                required
                minLength={mode === "signup" ? 8 : 1}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={mode === "signup" ? "At least 8 characters" : "Your password"}
              />
            </div>

            {mode === "signup" && (
              <>
                <div className="row-2">
                  <div className="field">
                    <label htmlFor="city">City</label>
                    <select id="city" value={city} onChange={(e) => setCity(e.target.value)}>
                      {CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="diet">Diet</label>
                    <select
                      id="diet"
                      value={diet}
                      onChange={(e) => setDiet(e.target.value as DietType)}
                    >
                      <option value="veg">Veg</option>
                      <option value="jain">Jain</option>
                      <option value="eggetarian">Eggetarian</option>
                      <option value="nonveg">Non-veg</option>
                    </select>
                  </div>
                </div>

                <div className="row-2">
                  <div className="field">
                    <label htmlFor="budget">Default Budget (₹)</label>
                    <input
                      id="budget"
                      type="number"
                      min={0}
                      value={budget}
                      onChange={(e) => setBudget(e.target.value)}
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="address">Address (optional)</label>
                    <input
                      id="address"
                      value={address}
                      onChange={(e) => setAddress(e.target.value)}
                      placeholder="Defaults to city centre"
                    />
                  </div>
                </div>

                <div className="field">
                  <label>Allergens to block</label>
                  <div className="chip-group">
                    {ALLERGENS.map((item) => (
                      <button
                        type="button"
                        key={item}
                        className={`chip ${allergens.includes(item) ? "selected" : ""}`}
                        onClick={() => toggleAllergen(item)}
                      >
                        {item}
                      </button>
                    ))}
                  </div>
                </div>
              </>
            )}

            {authError && <div className="alert alert-err">{authError}</div>}

            <button type="submit" className="btn btn-primary full-width" disabled={authLoading}>
              {authLoading ? "Please wait..." : mode === "signup" ? "Create Account" : "Log In"}
            </button>
          </form>
        </div>
      </main>
    );
  }

  return (
    <div>
      <header className="app-header">
        <div className="brand">
          <span className="brand-dot" />
          <span>Twiggy Genie</span>
        </div>
        <div className="profile-pills">
          <span className="pill">{user.name}</span>
          <span className="pill">{user.city}</span>
          <span className="pill">Diet: {user.diet}</span>
          <span className="pill">
            Allergens: {user.allergens.length ? user.allergens.join(", ") : "none"}
          </span>
          <span className="pill">Budget: ₹{user.budget}</span>
          <button type="button" className="btn btn-secondary" onClick={openEditProfile}>
            Edit profile
          </button>
          <button type="button" className="btn btn-secondary" onClick={handleLogout}>
            Log out
          </button>
        </div>
      </header>

      {profileNotice && (
        <div
          className={`alert ${
            cart && cart.safety_issues.length > 0 ? "alert-warn" : "alert-ok"
          } notice-bar`}
        >
          <span>{profileNotice}</span>
          <button
            type="button"
            className="notice-close"
            onClick={() => setProfileNotice("")}
            aria-label="Dismiss"
          >
            ✕
          </button>
        </div>
      )}

      {editOpen && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Edit profile">
          <div className="modal-card">
            <div className="panel-header" style={{ padding: "0 0 12px", borderBottom: "1px solid var(--border)" }}>
              <span>Edit profile</span>
              <button
                type="button"
                className="notice-close"
                onClick={() => setEditOpen(false)}
                aria-label="Close"
              >
                ✕
              </button>
            </div>
            <form onSubmit={handleSaveProfile} style={{ marginTop: 14 }}>
              <div className="field">
                <label htmlFor="edit-name">Name</label>
                <input
                  id="edit-name"
                  required
                  value={editName}
                  onChange={(e) => setEditName(e.target.value)}
                />
              </div>

              <div className="row-2">
                <div className="field">
                  <label htmlFor="edit-city">City</label>
                  <select
                    id="edit-city"
                    value={editCity}
                    onChange={(e) => setEditCity(e.target.value)}
                  >
                    {CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field">
                  <label htmlFor="edit-diet">Diet</label>
                  <select
                    id="edit-diet"
                    value={editDiet}
                    onChange={(e) => setEditDiet(e.target.value as DietType)}
                  >
                    <option value="veg">Veg</option>
                    <option value="jain">Jain</option>
                    <option value="eggetarian">Eggetarian</option>
                    <option value="nonveg">Non-veg</option>
                  </select>
                </div>
              </div>

              <div className="row-2">
                <div className="field">
                  <label htmlFor="edit-budget">Default Budget (₹)</label>
                  <input
                    id="edit-budget"
                    type="number"
                    min={0}
                    value={editBudget}
                    onChange={(e) => setEditBudget(e.target.value)}
                  />
                </div>
                <div className="field">
                  <label htmlFor="edit-address">Address (optional)</label>
                  <input
                    id="edit-address"
                    value={editAddress}
                    onChange={(e) => setEditAddress(e.target.value)}
                    placeholder="Defaults to city centre"
                  />
                </div>
              </div>

              <div className="field">
                <label>Allergens to block</label>
                <div className="checkbox-grid">
                  {ALLERGENS.map((item) => (
                    <label key={item} className="checkbox-item">
                      <input
                        type="checkbox"
                        checked={editAllergens.includes(item)}
                        onChange={() => toggleEditAllergen(item)}
                      />
                      <span>{item.replaceAll("_", " ")}</span>
                    </label>
                  ))}
                </div>
              </div>

              {editError && <div className="alert alert-err">{editError}</div>}

              <div className="preview-actions" style={{ justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={editSaving}
                  onClick={() => setEditOpen(false)}
                >
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={editSaving}>
                  {editSaving ? "Saving..." : "Save profile"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <main className="workspace">
        <section className="panel">
          <div className="panel-header">
            <span>Chat with Genie</span>
            <span className="muted">Powered by MCP tools</span>
          </div>

          <div className="chat-messages">
            {messages.map((m, idx) => (
              <div
                key={idx}
                className={`msg ${m.role === "user" ? "msg-user" : "msg-assistant"}`}
              >
                <FormattedMessage text={m.content} />
                {m.tool_calls && m.tool_calls.length > 0 && (
                  <div className="tool-trace">
                    {m.tool_calls.map((tc, i) => {
                      const summary = summarizeToolCall(tc);
                      return (
                        <div className="tool-row" key={i}>
                          <span
                            className={`badge ${
                              tc.status === "ok"
                                ? "badge-ok"
                                : tc.status === "blocked"
                                ? "badge-blocked"
                                : "badge-error"
                            }`}
                          >
                            {tc.status === "ok"
                              ? "✓ Done"
                              : tc.status === "blocked"
                              ? "Blocked"
                              : "Failed"}
                          </span>
                          <span className="tool-row-text">{summary.label}</span>
                          {summary.reason && (
                            <div className="tool-reason">{summary.reason}</div>
                          )}
                        </div>
                      );
                    })}
                    <details className="dev-details">
                      <summary className="tool-group-summary">Developer details</summary>
                      <div className="tool-trace">
                        {m.tool_calls.map((tc, i) => (
                          <details className="tool-item" key={i}>
                            <summary>
                              <span>{tc.tool}</span>
                              <span className="muted">({tc.status})</span>
                            </summary>
                            <pre className="tool-pre">
                              {JSON.stringify({ args: tc.args, result: tc.result }, null, 2)}
                            </pre>
                          </details>
                        ))}
                      </div>
                    </details>
                  </div>
                )}
              </div>
            ))}
            {sending && <div className="msg msg-assistant muted">Genie is thinking...</div>}
          </div>

          {pendingPreview && (
            <div className="preview-card">
              <strong>Order preview ready — awaiting your confirmation</strong>
              <div className="muted" style={{ marginTop: 4 }}>
                {pendingPreview.restaurant?.name} · Total ₹{pendingPreview.total_amount} · ETA{" "}
                {pendingPreview.eta_minutes} mins
              </div>
              {pendingPreview.warnings?.map((w, i) => (
                <div key={i} className="alert alert-warn" style={{ marginBottom: 4 }}>
                  {w}
                </div>
              ))}
              <div className="preview-actions">
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={sending}
                  onClick={() => sendChatText("Yes, place the order")}
                >
                  Yes, place order
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={sending}
                  onClick={() => sendChatText("No, don't place it yet")}
                >
                  No, wait
                </button>
              </div>
            </div>
          )}

          {chatError && (
            <div className="alert alert-err" style={{ margin: "0 16px 10px" }}>
              {chatError}
            </div>
          )}

          <form
            className="chat-form"
            onSubmit={(e) => {
              e.preventDefault();
              sendChatText(input);
            }}
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Try: order something spicy under ₹300..."
              disabled={sending}
            />
            <button type="submit" className="btn btn-primary" disabled={sending || !input.trim()}>
              Send
            </button>
          </form>
        </section>

        <aside className="side-stack">
          <section className="panel">
            <div className="panel-header">
              <span>Live Cart ({cart?.item_count ?? 0})</span>
              {cart && cart.items.length > 0 && (
                <button
                  type="button"
                  className="btn btn-secondary"
                  disabled={clearingCart || busyDishId !== null}
                  onClick={handleClearCart}
                >
                  {clearingCart ? (
                    <span className="btn-inline-spin">
                      <span className="spinner" /> Clearing...
                    </span>
                  ) : (
                    "Clear"
                  )}
                </button>
              )}
            </div>
            <div className="cart-body">
              {!cart || cart.items.length === 0 ? (
                <p className="muted">Your cart is empty. Ask Genie to add dishes!</p>
              ) : (
                <>
                  <div className="muted" style={{ marginBottom: 8 }}>
                    <strong>{cart.restaurant?.name}</strong> · {cart.restaurant?.city}
                    {cart.eta_minutes ? ` · ETA ${cart.eta_minutes} mins` : ""}
                  </div>
                  {cart.items.map((item) => {
                    const itemIssues = cart.safety_issues.filter(
                      (s) => s.dish_id === item.dish_id
                    );
                    const isBlocked = itemIssues.length > 0;
                    return (
                      <div
                        className={`cart-item ${isBlocked ? "cart-item-blocked" : ""}`}
                        key={item.dish_id}
                      >
                        <div style={{ flex: 1 }}>
                          <div style={{ fontWeight: 600 }}>
                            {item.name}{" "}
                            {isBlocked && <span className="badge badge-error">Not allowed</span>}
                          </div>
                          <div className="muted">
                            ₹{item.unit_price} · {item.veg_type}
                            {item.jain_friendly ? " · Jain" : ""}
                          </div>
                          {itemIssues.map((issue, idx) => (
                            <div className="tool-reason" key={idx} style={{ marginTop: 4 }}>
                              {issue.message}
                            </div>
                          ))}
                          {isBlocked && (
                            <button
                              type="button"
                              className="btn btn-danger"
                              style={{ marginTop: 6, padding: "4px 9px", fontSize: "0.78rem" }}
                              disabled={busyDishId === item.dish_id || clearingCart}
                              onClick={() => handleCartQty(item.dish_id, 0)}
                            >
                              Remove
                            </button>
                          )}
                        </div>
                        <div className="qty-controls">
                          <button
                            type="button"
                            className="qty-btn"
                            disabled={busyDishId === item.dish_id || clearingCart}
                            onClick={() => handleCartQty(item.dish_id, item.quantity - 1)}
                          >
                            -
                          </button>
                          <span className="qty-value">
                            {busyDishId === item.dish_id ? (
                              <span className="spinner" aria-label="Saving" />
                            ) : (
                              item.quantity
                            )}
                          </span>
                          <button
                            type="button"
                            className="qty-btn"
                            disabled={busyDishId === item.dish_id || clearingCart || isBlocked}
                            onClick={() => handleCartQty(item.dish_id, item.quantity + 1)}
                          >
                            +
                          </button>
                        </div>
                      </div>
                    );
                  })}
                  {cart.budget_exceeded && (
                    <div className="alert alert-warn">
                      Above your default budget of ₹{cart.budget}.
                    </div>
                  )}
                  {cart.requires_high_value_confirm && (
                    <div className="alert alert-warn">
                      Above ₹2,000 — Genie will ask for extra confirmation before ordering.
                    </div>
                  )}
                  <div className="cart-total">
                    <span>Total</span>
                    <span>₹{cart.total_amount}</span>
                  </div>
                </>
              )}
            </div>
          </section>

          {activeOrder && (
            <section className="panel">
              <div className="panel-header">
                <span>Latest Order</span>
                <span className="badge badge-ok">{activeOrder.status}</span>
              </div>
              <div className="cart-body">
                <div className="muted">
                  <strong>{activeOrder.id}</strong> · {activeOrder.restaurant.name}
                </div>
                <div className="muted" style={{ marginTop: 4 }}>
                  ₹{activeOrder.total_amount} · ETA {activeOrder.eta_minutes} mins
                </div>
                {activeOrder.status !== "CANCELLED" && (
                  <div className="order-steps">
                    {ORDER_STEPS.map((step, i) => {
                      const currentIdx = ORDER_STEPS.indexOf(activeOrder.status);
                      return (
                        <span
                          key={step}
                          className={`order-step ${i <= currentIdx ? "done" : ""}`}
                        >
                          {step.replaceAll("_", " ")}
                        </span>
                      );
                    })}
                  </div>
                )}
                <div className="preview-actions">
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => handleOrderAction("refresh")}
                  >
                    Refresh
                  </button>
                  {activeOrder.status !== "DELIVERED" && activeOrder.status !== "CANCELLED" && (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => handleOrderAction("advance")}
                    >
                      Advance step
                    </button>
                  )}
                  {activeOrder.can_cancel && (
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={() => handleOrderAction("cancel")}
                    >
                      Cancel
                    </button>
                  )}
                </div>
              </div>
            </section>
          )}
        </aside>
      </main>
    </div>
  );
}
