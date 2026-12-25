"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  MapPin,
  RotateCcw,
  ShieldCheck,
  Sparkles,
  UserCog,
} from "lucide-react";
import { AuthProfileModal } from "@/components/AuthProfileModal";
import { CartPanel } from "@/components/CartPanel";
import { ChatPanel } from "@/components/ChatPanel";
import { OrderTracker } from "@/components/OrderTracker";
import { fetchCart, fetchOrders, getProfile, streamChat } from "@/lib/api";
import type {
  CartSnapshot,
  ChatMessage,
  OrderRecord,
  UserProfile,
  WeatherInfo,
} from "@/lib/types";
import { buildQuickOrderChips, fetchOpenMeteoWeather } from "@/lib/weather";

const STORAGE_TOKEN_KEY = "twiggy_genie_token";

export default function HomePage() {
  const [token, setToken] = useState<string | null>(null);
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [authModalOpen, setAuthModalOpen] = useState(false);
  const [booting, setBooting] = useState(true);

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sending, setSending] = useState(false);
  const abortRef = useRef<AbortController | null>(null);

  const [cart, setCart] = useState<CartSnapshot | null>(null);
  const [orders, setOrders] = useState<OrderRecord[]>([]);
  const [activeOrder, setActiveOrder] = useState<OrderRecord | null>(null);
  const [weather, setWeather] = useState<WeatherInfo | null>(null);

  const refreshUserState = useCallback(async (activeToken: string) => {
    const [cartData, orderData] = await Promise.all([
      fetchCart(activeToken),
      fetchOrders(activeToken),
    ]);
    setCart(cartData);
    setOrders(orderData.orders);
    if (orderData.orders.length > 0) {
      setActiveOrder((prev) => {
        if (prev) {
          const match = orderData.orders.find((o) => o.id === prev.id);
          if (match) return match;
        }
        return orderData.orders[0];
      });
    } else {
      setActiveOrder(null);
    }
  }, []);

  useEffect(() => {
    const saved = window.localStorage.getItem(STORAGE_TOKEN_KEY);
    if (!saved) {
      setAuthModalOpen(true);
      setBooting(false);
      return;
    }
    getProfile(saved)
      .then(async (prof) => {
        setToken(saved);
        setProfile(prof);
        await refreshUserState(saved);
      })
      .catch(() => {
        window.localStorage.removeItem(STORAGE_TOKEN_KEY);
        setAuthModalOpen(true);
      })
      .finally(() => setBooting(false));
  }, [refreshUserState]);

  useEffect(() => {
    if (!profile) return;
    const controller = new AbortController();
    fetchOpenMeteoWeather(profile.lat, profile.lng, controller.signal).then(
      (info) => setWeather(info)
    );
    return () => controller.abort();
  }, [profile?.lat, profile?.lng]);

  const quickChips = useMemo(
    () => buildQuickOrderChips(profile?.city ?? "Bengaluru", weather),
    [profile?.city, weather]
  );

  async function handleAuthenticated(newToken: string, newProfile: UserProfile) {
    window.localStorage.setItem(STORAGE_TOKEN_KEY, newToken);
    setToken(newToken);
    setProfile(newProfile);
    setMessages([]);
    await refreshUserState(newToken);
  }

  function handleLogout() {
    abortRef.current?.abort();
    window.localStorage.removeItem(STORAGE_TOKEN_KEY);
    setToken(null);
    setProfile(null);
    setCart(null);
    setOrders([]);
    setActiveOrder(null);
    setMessages([]);
    setAuthModalOpen(true);
  }

  function handleOrderUpdate(updated: OrderRecord) {
    setActiveOrder(updated);
    setOrders((prev) => {
      const idx = prev.findIndex((o) => o.id === updated.id);
      if (idx === -1) return [updated, ...prev];
      const next = [...prev];
      next[idx] = updated;
      return next;
    });
  }

  async function handleOrderPlaced(order: OrderRecord) {
    handleOrderUpdate(order);
    if (token) {
      try {
        setCart(await fetchCart(token));
      } catch {
        setCart(null);
      }
    }
  }

  async function handleSend(text: string) {
    if (!token || sending) {
      if (!token) setAuthModalOpen(true);
      return;
    }

    const userMsg: ChatMessage = {
      id: `u_${crypto.randomUUID()}`,
      role: "user",
      content: text,
      timestamp: new Date().toISOString(),
    };
    const assistantId = `a_${crypto.randomUUID()}`;
    const assistantMsg: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      toolCalls: [],
      streaming: true,
      timestamp: new Date().toISOString(),
    };

    const history = messages
      .filter((m) => m.content && !m.error)
      .map((m) => ({ role: m.role, content: m.content }));

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    setSending(true);

    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChat(
        token,
        { message: text, history },
        {
          onToolCall: (trace) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, toolCalls: [...(m.toolCalls ?? []), trace] }
                  : m
              )
            );
          },
          onToolResult: (trace) => {
            setMessages((prev) =>
              prev.map((m) => {
                if (m.id !== assistantId) return m;
                const list = [...(m.toolCalls ?? [])];
                const idx = list.findIndex((t) => t.id === trace.id);
                if (idx >= 0) {
                  list[idx] = trace;
                } else {
                  list.push(trace);
                }
                return { ...m, toolCalls: list };
              })
            );
          },
          onTextDelta: (delta) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, content: m.content + delta }
                  : m
              )
            );
          },
          onCartUpdated: (updatedCart) => {
            setCart(updatedCart);
          },
          onOrderUpdated: (updatedOrder) => {
            handleOrderUpdate(updatedOrder);
          },
          onDone: (finalText) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? {
                      ...m,
                      content: m.content || finalText,
                      streaming: false,
                    }
                  : m
              )
            );
          },
          onError: (msg) => {
            setMessages((prev) =>
              prev.map((m) =>
                m.id === assistantId
                  ? { ...m, error: msg, streaming: false }
                  : m
              )
            );
          },
        },
        controller.signal
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId
              ? {
                  ...m,
                  error:
                    err instanceof Error ? err.message : "Streaming interrupted.",
                  streaming: false,
                }
              : m
          )
        );
      } else {
        setMessages((prev) =>
          prev.map((m) =>
            m.id === assistantId ? { ...m, streaming: false } : m
          )
        );
      }
    } finally {
      setSending(false);
      abortRef.current = null;
    }
  }

  return (
    <div className="flex h-screen flex-col bg-[#faf8f5]">
      {/* Top Header */}
      <header className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[#e6e0d6] bg-white px-4 py-3 sm:px-6">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-600 text-white shadow-xs">
            <Sparkles className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-sm font-extrabold tracking-tight text-[#18181b] sm:text-base">
              Twiggy Genie
            </h1>
            <p className="text-[11px] text-[#64615b]">
              Gemini 3.5 Flash-Lite · Remote MCP · Code-Enforced Guardrails
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {profile && (
            <>
              <span className="inline-flex items-center gap-1 rounded-full bg-[#f4f1ec] px-2.5 py-1 text-[11px] font-semibold text-[#18181b]">
                <MapPin className="h-3 w-3 text-orange-600" />
                {profile.city}
              </span>
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold capitalize text-emerald-800">
                <ShieldCheck className="h-3 w-3" />
                {profile.diet}
                {profile.allergens.length > 0
                  ? ` · no ${profile.allergens.join(", ")}`
                  : ""}
              </span>
              {profile.budget && (
                <span className="rounded-full bg-orange-50 px-2.5 py-1 text-[11px] font-semibold text-orange-800">
                  ₹{profile.budget}
                </span>
              )}
            </>
          )}

          {messages.length > 0 && (
            <button
              type="button"
              onClick={() => {
                abortRef.current?.abort();
                setMessages([]);
              }}
              className="inline-flex items-center gap-1 rounded-xl border border-[#e6e0d6] bg-white px-3 py-1.5 text-xs font-semibold text-[#64615b] transition hover:border-stone-400 hover:text-[#18181b]"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              New Chat
            </button>
          )}

          <button
            type="button"
            onClick={() => setAuthModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-xl bg-[#18181b] px-3 py-1.5 text-xs font-bold text-white transition hover:bg-stone-800"
          >
            <UserCog className="h-3.5 w-3.5" />
            {profile ? "Profile" : "Sign In"}
          </button>
        </div>
      </header>

      {/* Main Split Workspace */}
      <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 overflow-hidden p-4 lg:grid-cols-12">
        <div className="flex min-h-0 flex-col lg:col-span-7 xl:col-span-8">
          <ChatPanel
            messages={messages}
            quickChips={quickChips}
            weather={weather}
            sending={sending}
            onSend={handleSend}
            onStop={() => abortRef.current?.abort()}
          />
        </div>

        <aside className="soft-scroll flex min-h-0 flex-col gap-4 overflow-y-auto lg:col-span-5 xl:col-span-4">
          {token && !booting ? (
            <>
              <CartPanel
                token={token}
                cart={cart}
                onCartChange={setCart}
                onOrderPlaced={handleOrderPlaced}
              />
              <OrderTracker
                token={token}
                activeOrder={activeOrder}
                recentOrders={orders}
                onOrderUpdate={handleOrderUpdate}
                onSelectOrder={setActiveOrder}
              />
            </>
          ) : (
            <div className="rounded-2xl border border-dashed border-[#e6e0d6] bg-white p-6 text-center text-xs text-[#64615b]">
              {booting
                ? "Loading your session..."
                : "Sign in or pick a quick demo profile to unlock your live cart and order tracker."}
            </div>
          )}
        </aside>
      </main>

      <AuthProfileModal
        open={authModalOpen}
        token={token}
        profile={profile}
        onClose={() => setAuthModalOpen(false)}
        onAuthenticated={handleAuthenticated}
        onProfileUpdated={(updated) => setProfile(updated)}
        onLogout={handleLogout}
      />
    </div>
  );
}
