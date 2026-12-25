"use client";

import { useEffect, useState } from "react";
import {
  Ban,
  Bike,
  CheckCircle2,
  ChefHat,
  Clock,
  PackageCheck,
  Radio,
  Receipt,
} from "lucide-react";
import { ApiError, cancelOrder, streamOrderStatus } from "@/lib/api";
import type { OrderRecord, OrderStatus } from "@/lib/types";

const LIFECYCLE_STEPS: Array<{
  status: OrderStatus;
  label: string;
  windowLabel: string;
  Icon: typeof Receipt;
}> = [
  { status: "PLACED", label: "Placed", windowLabel: "0–15s", Icon: Receipt },
  { status: "ACCEPTED", label: "Accepted", windowLabel: "15–35s", Icon: CheckCircle2 },
  { status: "PREPARING", label: "Preparing", windowLabel: "35–60s", Icon: ChefHat },
  { status: "OUT_FOR_DELIVERY", label: "On the way", windowLabel: "60–90s", Icon: Bike },
  { status: "DELIVERED", label: "Delivered", windowLabel: "90s+", Icon: PackageCheck },
];

interface OrderTrackerProps {
  token: string;
  activeOrder: OrderRecord | null;
  recentOrders: OrderRecord[];
  onOrderUpdate: (order: OrderRecord) => void;
  onSelectOrder: (order: OrderRecord) => void;
}

export function OrderTracker({
  token,
  activeOrder,
  recentOrders,
  onOrderUpdate,
  onSelectOrder,
}: OrderTrackerProps) {
  const [streaming, setStreaming] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [displayElapsed, setDisplayElapsed] = useState<number>(0);

  useEffect(() => {
    if (!activeOrder) return;
    setDisplayElapsed(activeOrder.elapsed_seconds);

    if (activeOrder.status === "DELIVERED" || activeOrder.status === "CANCELLED") {
      setStreaming(false);
      return;
    }

    const controller = new AbortController();
    setStreaming(true);
    setError(null);

    streamOrderStatus(
      token,
      activeOrder.id,
      (updated) => {
        setDisplayElapsed(updated.elapsed_seconds);
        onOrderUpdate(updated);
        if (updated.status === "DELIVERED" || updated.status === "CANCELLED") {
          setStreaming(false);
        }
      },
      (msg) => {
        setError(msg);
        setStreaming(false);
      },
      controller.signal
    ).catch(() => {
      setStreaming(false);
    });

    const ticker = window.setInterval(() => {
      setDisplayElapsed((prev) => prev + 1);
    }, 1000);

    return () => {
      controller.abort();
      window.clearInterval(ticker);
      setStreaming(false);
    };
  }, [activeOrder?.id, activeOrder?.status === "DELIVERED" || activeOrder?.status === "CANCELLED", token]);

  async function handleCancel() {
    if (!activeOrder) return;
    setCancelling(true);
    setError(null);
    try {
      const updated = await cancelOrder(token, activeOrder.id);
      onOrderUpdate(updated);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not cancel order.");
    } finally {
      setCancelling(false);
    }
  }

  const stepIndex = activeOrder
    ? LIFECYCLE_STEPS.findIndex((s) => s.status === activeOrder.status)
    : -1;

  return (
    <section className="flex flex-1 flex-col rounded-2xl border border-[#e6e0d6] bg-white shadow-xs">
      <div className="flex items-center justify-between border-b border-[#e6e0d6] px-4 py-3">
        <div className="flex items-center gap-2">
          <Radio
            className={`h-4 w-4 ${
              streaming ? "animate-pulse text-emerald-600" : "text-[#64615b]"
            }`}
          />
          <h2 className="text-sm font-bold text-[#18181b]">Order Tracker</h2>
        </div>
        {streaming && (
          <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wide text-emerald-800">
            Live SSE
          </span>
        )}
      </div>

      <div className="soft-scroll flex-1 space-y-4 overflow-y-auto p-4">
        {!activeOrder ? (
          <div className="flex flex-col items-center justify-center rounded-xl border border-dashed border-[#e6e0d6] bg-[#faf8f5] px-4 py-8 text-center">
            <Bike className="mb-2 h-6 w-6 text-stone-400" />
            <p className="text-xs font-semibold text-[#18181b]">No active order</p>
            <p className="mt-0.5 text-[11px] text-[#64615b]">
              Once you place an order, live status updates stream here in real time.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="flex items-start justify-between gap-2 rounded-xl bg-[#faf8f5] px-3 py-2.5">
              <div>
                <div className="font-mono-code text-[11px] font-bold text-[#18181b]">
                  {activeOrder.id.slice(0, 16)}…
                </div>
                <div className="mt-0.5 text-[11px] text-[#64615b]">
                  {activeOrder.restaurant_id} · ₹{activeOrder.subtotal} ·{" "}
                  {activeOrder.items.length} item(s)
                </div>
              </div>
              <div className="text-right">
                <span
                  className={`inline-block rounded-full px-2 py-0.5 text-[10px] font-bold ${
                    activeOrder.status === "CANCELLED"
                      ? "bg-red-100 text-red-700"
                      : activeOrder.status === "DELIVERED"
                        ? "bg-emerald-100 text-emerald-800"
                        : "bg-orange-100 text-orange-800"
                  }`}
                >
                  {activeOrder.status.replaceAll("_", " ")}
                </span>
                <div className="mt-1 flex items-center justify-end gap-1 text-[10px] text-[#64615b]">
                  <Clock className="h-3 w-3" />
                  {displayElapsed}s · ETA {activeOrder.delivery_eta}m
                </div>
              </div>
            </div>

            {activeOrder.status === "CANCELLED" ? (
              <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 px-3 py-2.5 text-xs font-medium text-red-800">
                <Ban className="h-4 w-4 shrink-0" />
                This order was cancelled prior to dispatch.
              </div>
            ) : (
              <div className="space-y-2">
                {LIFECYCLE_STEPS.map(({ status, label, windowLabel, Icon }, idx) => {
                  const done = stepIndex > idx || activeOrder.status === "DELIVERED";
                  const current = stepIndex === idx && activeOrder.status !== "DELIVERED";
                  return (
                    <div key={status} className="flex items-center gap-2.5">
                      <div
                        className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full border transition ${
                          done
                            ? "border-emerald-600 bg-emerald-600 text-white"
                            : current
                              ? "border-orange-600 bg-orange-50 text-orange-600 ring-2 ring-orange-200"
                              : "border-[#e6e0d6] bg-[#faf8f5] text-stone-400"
                        }`}
                      >
                        <Icon className="h-3.5 w-3.5" />
                      </div>
                      <div className="flex flex-1 items-center justify-between text-xs">
                        <span
                          className={
                            done || current
                              ? "font-bold text-[#18181b]"
                              : "font-medium text-[#64615b]"
                          }
                        >
                          {label}
                        </span>
                        <span className="font-mono-code text-[10px] text-[#64615b]">
                          {windowLabel}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            {error && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-[11px] font-medium text-red-700">
                {error}
              </div>
            )}

            {activeOrder.status !== "CANCELLED" && activeOrder.status !== "DELIVERED" && (
              <button
                type="button"
                disabled={!activeOrder.can_cancel || cancelling}
                onClick={handleCancel}
                className="w-full rounded-xl border border-red-200 bg-white px-3 py-2 text-xs font-bold text-red-600 transition hover:bg-red-50 disabled:cursor-not-allowed disabled:border-[#e6e0d6] disabled:text-stone-400"
              >
                {cancelling
                  ? "Cancelling..."
                  : activeOrder.can_cancel
                    ? "Cancel Order"
                    : "Cannot Cancel (Out for Delivery)"}
              </button>
            )}
          </div>
        )}

        {recentOrders.length > 0 && (
          <div className="border-t border-[#e6e0d6] pt-3">
            <div className="mb-2 text-[10px] font-bold uppercase tracking-wider text-[#64615b]">
              Recent Orders (Memory)
            </div>
            <div className="space-y-1.5">
              {recentOrders.slice(0, 5).map((ord) => {
                const selected = activeOrder?.id === ord.id;
                return (
                  <button
                    key={ord.id}
                    type="button"
                    onClick={() => onSelectOrder(ord)}
                    className={`flex w-full items-center justify-between rounded-xl border px-3 py-2 text-left text-[11px] transition ${
                      selected
                        ? "border-orange-300 bg-orange-50/70"
                        : "border-[#e6e0d6] bg-[#faf8f5] hover:border-stone-400"
                    }`}
                  >
                    <div className="min-w-0">
                      <div className="truncate font-semibold text-[#18181b]">
                        {ord.items.map((i) => `${i.quantity}x ${i.dish_name}`).join(", ")}
                      </div>
                      <div className="text-[10px] text-[#64615b]">
                        {ord.restaurant_id} · ₹{ord.subtotal}
                      </div>
                    </div>
                    <span className="ml-2 shrink-0 rounded-full bg-white px-2 py-0.5 text-[9px] font-bold text-[#64615b]">
                      {ord.status.replaceAll("_", " ")}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </section>
  );
}
