"use client";

import { useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  Minus,
  Plus,
  ShoppingBag,
  Trash2,
} from "lucide-react";
import {
  ApiError,
  clearCart,
  placeOrder,
  previewOrder,
  removeCartItem,
  stripRestaurantDataTags,
  updateCartItemQty,
} from "@/lib/api";
import type { CartSnapshot, OrderRecord } from "@/lib/types";

interface CartPanelProps {
  token: string;
  cart: CartSnapshot | null;
  onCartChange: (cart: CartSnapshot) => void;
  onOrderPlaced: (order: OrderRecord) => void;
}

export function CartPanel({
  token,
  cart,
  onCartChange,
  onOrderPlaced,
}: CartPanelProps) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pendingConfirmId, setPendingConfirmId] = useState<string | null>(null);
  const [highValueAck, setHighValueAck] = useState(false);

  const items = cart?.items ?? [];
  const restaurant = cart?.restaurant ?? null;
  const requiresHv = Boolean(cart?.requires_high_value_ack);

  async function runAction(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleQty(dishId: string, nextQty: number) {
    setPendingConfirmId(null);
    await runAction(async () => {
      const updated =
        nextQty <= 0
          ? await removeCartItem(token, dishId)
          : await updateCartItemQty(token, dishId, nextQty);
      onCartChange(updated);
    });
  }

  async function handleClear() {
    setPendingConfirmId(null);
    setHighValueAck(false);
    await runAction(async () => {
      onCartChange(await clearCart(token));
    });
  }

  async function handlePreview() {
    await runAction(async () => {
      const preview = await previewOrder(token);
      setPendingConfirmId(preview.confirmation_id);
      setHighValueAck(false);
      onCartChange(preview);
    });
  }

  async function handlePlace() {
    if (!pendingConfirmId) return;
    await runAction(async () => {
      const order = await placeOrder(token, pendingConfirmId, highValueAck);
      setPendingConfirmId(null);
      setHighValueAck(false);
      onOrderPlaced(order);
    });
  }

  return (
    <section className="flex flex-col rounded-2xl border border-[#e6e0d6] bg-white shadow-xs">
      <div className="flex items-center justify-between border-b border-[#e6e0d6] px-4 py-3">
        <div className="flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-orange-600" />
          <h2 className="text-sm font-bold text-[#18181b]">Live Cart</h2>
          {cart && cart.item_count > 0 && (
            <span className="rounded-full bg-orange-100 px-2 py-0.5 text-[11px] font-bold text-orange-800">
              {cart.item_count}
            </span>
          )}
        </div>
        {items.length > 0 && (
          <button
            type="button"
            disabled={busy}
            onClick={handleClear}
            className="text-xs font-semibold text-[#64615b] transition hover:text-red-600 disabled:opacity-50"
          >
            Clear
          </button>
        )}
      </div>

      <div className="p-4">
        {items.length === 0 || !restaurant ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#e6e0d6] bg-[#faf8f5] px-4 py-8 text-center">
            <ShoppingBag className="mb-2 h-6 w-6 text-stone-400" />
            <p className="text-xs font-semibold text-[#18181b]">Your cart is empty</p>
            <p className="mt-0.5 text-[11px] text-[#64615b]">
              Ask Genie in English or Hinglish to discover safe dishes and add them here.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="rounded-xl bg-[#faf8f5] px-3 py-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="truncate text-xs font-bold text-[#18181b]">
                  {restaurant.name}
                  <span className="ml-1.5 font-normal text-[#64615b]">
                    ({restaurant.id})
                  </span>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    restaurant.is_open
                      ? "bg-emerald-100 text-emerald-800"
                      : "bg-red-100 text-red-700"
                  }`}
                >
                  {restaurant.is_open ? "Open" : "Closed"}
                </span>
              </div>
              <p className="mt-1 line-clamp-2 text-[11px] text-[#64615b]">
                {stripRestaurantDataTags(restaurant.description)}
              </p>
            </div>

            <div className="soft-scroll max-h-56 space-y-2 overflow-y-auto pr-0.5">
              {items.map((item) => (
                <div
                  key={item.dish_id}
                  className="flex items-center justify-between gap-2 rounded-xl border border-[#e6e0d6]/80 px-3 py-2"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`inline-block h-2 w-2 shrink-0 rounded-full ${
                          item.veg_type === "veg"
                            ? "bg-emerald-600"
                            : item.veg_type === "egg"
                              ? "bg-amber-500"
                              : "bg-red-600"
                        }`}
                      />
                      <span className="truncate text-xs font-semibold text-[#18181b]">
                        {item.dish_name}
                      </span>
                    </div>
                    <div className="mt-0.5 flex items-center gap-2 text-[11px] text-[#64615b]">
                      <span>₹{item.price}</span>
                      <span>·</span>
                      <span className="font-mono-code text-[10px]">{item.dish_id}</span>
                      {item.jain_friendly && (
                        <span className="rounded bg-emerald-50 px-1 py-0.5 text-[9px] font-semibold text-emerald-700">
                          Jain
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleQty(item.dish_id, item.quantity - 1)}
                      className="flex h-6 w-6 items-center justify-center rounded-lg border border-[#e6e0d6] text-[#18181b] hover:bg-[#f4f1ec] disabled:opacity-50"
                      aria-label={`Decrease quantity of ${item.dish_name}`}
                    >
                      {item.quantity === 1 ? (
                        <Trash2 className="h-3 w-3 text-red-500" />
                      ) : (
                        <Minus className="h-3 w-3" />
                      )}
                    </button>
                    <span className="w-5 text-center text-xs font-bold text-[#18181b]">
                      {item.quantity}
                    </span>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => handleQty(item.dish_id, item.quantity + 1)}
                      className="flex h-6 w-6 items-center justify-center rounded-lg border border-[#e6e0d6] text-[#18181b] hover:bg-[#f4f1ec] disabled:opacity-50"
                      aria-label={`Increase quantity of ${item.dish_name}`}
                    >
                      <Plus className="h-3 w-3" />
                    </button>
                    <span className="ml-1 w-12 text-right text-xs font-bold text-[#18181b]">
                      ₹{item.line_total}
                    </span>
                  </div>
                </div>
              ))}
            </div>

            {requiresHv && (
              <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] text-amber-900">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                <div>
                  <span className="font-bold">High-value cart (&gt; ₹2,000).</span>{" "}
                  Explicit confirmation is required before placing this order.
                </div>
              </div>
            )}

            <div className="space-y-1.5 border-t border-[#e6e0d6] pt-3 text-xs">
              <div className="flex items-center justify-between text-[#64615b]">
                <span className="flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" />
                  Estimated ETA
                </span>
                <span className="font-semibold text-[#18181b]">
                  {cart?.delivery_eta ? `${cart.delivery_eta} mins` : "—"}
                </span>
              </div>
              <div className="flex items-center justify-between text-sm font-bold text-[#18181b]">
                <span>Subtotal</span>
                <span>₹{cart?.subtotal ?? 0}</span>
              </div>
            </div>

            {error && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-[11px] font-medium text-red-700">
                {error}
              </div>
            )}

            {!pendingConfirmId ? (
              <button
                type="button"
                disabled={busy || !restaurant.is_open}
                onClick={handlePreview}
                className="w-full rounded-xl bg-[#18181b] px-4 py-2.5 text-xs font-bold text-white transition hover:bg-stone-800 disabled:opacity-50"
              >
                {busy ? "Checking guardrails..." : "Preview Order (Generate Confirmation ID)"}
              </button>
            ) : (
              <div className="space-y-2 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-emerald-900">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                  Preview locked ·{" "}
                  <span className="font-mono-code text-[10px]">
                    {pendingConfirmId.slice(0, 14)}…
                  </span>
                </div>
                {requiresHv && (
                  <label className="flex cursor-pointer items-center gap-2 text-[11px] font-medium text-amber-950">
                    <input
                      type="checkbox"
                      checked={highValueAck}
                      onChange={(e) => setHighValueAck(e.target.checked)}
                      className="h-3.5 w-3.5 accent-orange-600"
                    />
                    I confirm placing this ₹{cart?.subtotal} order (&gt; ₹2,000)
                  </label>
                )}
                <button
                  type="button"
                  disabled={busy || (requiresHv && !highValueAck)}
                  onClick={handlePlace}
                  className="w-full rounded-xl bg-orange-600 px-4 py-2 text-xs font-bold text-white transition hover:bg-orange-700 disabled:opacity-50"
                >
                  {busy ? "Placing order..." : `Confirm & Place Order · ₹${cart?.subtotal}`}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
}
