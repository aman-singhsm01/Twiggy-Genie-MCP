import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Check,
  Clock,
  Copy,
  Crown,
  History,
  MapPin,
  Minus,
  Package,
  Plus,
  RotateCcw,
  Search,
  Share2,
  ShieldCheck,
  ShoppingBag,
  Trash2,
  Users,
  X,
  XCircle,
} from "lucide-react";
import {
  addCartItem,
  addGroupCartItem,
  cancelOrder,
  clearCart,
  createGroupCart,
  getGroupCart,
  getRestaurantMenu,
  joinGroupCart,
  setGroupCartReady,
  syncGroupCartToCart,
} from "../lib/api";
import {
  ORDER_STEPS,
  type CartState,
  type GroupCartState,
  type MenuDish,
  type OrderState,
  type UserProfile,
} from "../types";

interface CartAndTrackerPanelProps {
  token: string;
  user: UserProfile;
  cart: CartState;
  orders: OrderState[];
  activeOrder: OrderState | null;
  groupCart: GroupCartState | null;
  onCartChange: (cart: CartState) => void;
  onOrderChange: (order: OrderState) => void;
  onRefreshOrders: () => void;
  onGroupCartChange: (gc: GroupCartState | null) => void;
  onQuickPreviewInChat: () => void;
}

const STATUS_LABELS: Record<string, string> = {
  PLACED: "Placed",
  ACCEPTED: "Accepted",
  PREPARING: "Preparing",
  OUT_FOR_DELIVERY: "Out for Delivery",
  DELIVERED: "Delivered",
  CANCELLED: "Cancelled",
};

export const CartAndTrackerPanel: React.FC<CartAndTrackerPanelProps> = ({
  token,
  user,
  cart,
  orders,
  activeOrder,
  groupCart,
  onCartChange,
  onOrderChange,
  onRefreshOrders,
  onGroupCartChange,
  onQuickPreviewInChat,
}) => {
  const [busyDishId, setBusyDishId] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [reorderingId, setReorderingId] = useState<string | null>(null);
  const [joinCode, setJoinCode] = useState("");
  const [groupMenu, setGroupMenu] = useState<MenuDish[]>([]);
  const [groupSearch, setGroupSearch] = useState("");
  const [groupError, setGroupError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const panelRef = useRef<HTMLDivElement | null>(null);
  const prevGroupStatusRef = useRef<string | undefined>(groupCart?.status);

  useEffect(() => {
    prevGroupStatusRef.current = groupCart?.status;
  }, [groupCart?.code, groupCart?.status]);

  // Load ALL safe dishes for the group cart restaurant so members can quick-add OR search the full menu
  useEffect(() => {
    if (!groupCart || groupCart.status === "ORDERED") {
      setGroupMenu([]);
      setGroupSearch("");
      return;
    }
    let cancelled = false;
    getRestaurantMenu(token, groupCart.restaurant_id)
      .then((res) => {
        if (!cancelled) {
          setGroupMenu(res.dishes.filter((d) => d.is_safe_for_user));
        }
      })
      .catch(() => {
        if (!cancelled) setGroupMenu([]);
      });
    return () => {
      cancelled = true;
    };
  }, [groupCart?.restaurant_id, groupCart?.status, token]);

  // Live-sync shared group cart every 3s so all members see joins, items, ordered state, and post-delivery cleanup
  useEffect(() => {
    if (!groupCart?.code) return;
    let cancelled = false;
    const code = groupCart.code;

    const syncGroupCart = async () => {
      try {
        const latest = await getGroupCart(token, code);
        if (!cancelled) {
          onGroupCartChange(latest);
          if (latest.status === "ORDERED" && prevGroupStatusRef.current !== "ORDERED") {
            onRefreshOrders();
          }
          prevGroupStatusRef.current = latest.status;
        }
      } catch (err) {
        const status =
          err && typeof err === "object" && "status" in err
            ? (err as { status?: number }).status
            : undefined;
        if (!cancelled && status === 404) {
          // Group cart was removed after delivery — clear for all members and refresh history
          onGroupCartChange(null);
          window.history.replaceState({}, "", "/");
          onRefreshOrders();
        }
      }
    };

    const intervalId = window.setInterval(syncGroupCart, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [groupCart?.code, token, onGroupCartChange, onRefreshOrders]);

  const filteredGroupMenu = useMemo(() => {
    const q = groupSearch.trim().toLowerCase();
    if (!q) return groupMenu.slice(0, 6);
    return groupMenu.filter((dish) => {
      const haystack = `${dish.name} ${dish.veg_type} ${dish.jain_friendly ? "jain" : ""}`.toLowerCase();
      return haystack.includes(q);
    });
  }, [groupMenu, groupSearch]);

  const memberSubtotals = useMemo(() => {
    const map: Record<string, number> = {};
    for (const bucket of groupCart?.per_member ?? []) {
      map[bucket.user_id] = bucket.subtotal;
    }
    return map;
  }, [groupCart?.per_member]);

  const handleIncrement = async (dishId: string) => {
    setBusyDishId(dishId);
    try {
      const updated = await addCartItem(token, dishId, 1);
      onCartChange(updated);
    } finally {
      setBusyDishId(null);
    }
  };

  const handleDecrement = async (dishId: string, currentQty: number) => {
    setBusyDishId(dishId);
    try {
      if (currentQty <= 1) {
        const updated = await addCartItem(token, dishId, 0);
        onCartChange(updated);
      } else {
        await addCartItem(token, dishId, 0);
        const updated = await addCartItem(token, dishId, currentQty - 1);
        onCartChange(updated);
      }
    } finally {
      setBusyDishId(null);
    }
  };

  const handleClearCart = async () => {
    const updated = await clearCart(token);
    onCartChange(updated);
  };

  const handleCancelOrder = async () => {
    if (!activeOrder) return;
    setCancelling(true);
    try {
      const updated = await cancelOrder(token, activeOrder.order_id);
      onOrderChange(updated);
    } finally {
      setCancelling(false);
    }
  };

  const handleReorder = async (order: OrderState) => {
    if (!order.items || order.items.length === 0) return;
    setReorderingId(order.order_id);
    try {
      let latestCart = await clearCart(token);
      for (let i = 0; i < order.items.length; i++) {
        const item = order.items[i];
        latestCart = await addCartItem(token, item.dish_id, item.quantity, i === 0);
      }
      onCartChange(latestCart);
      panelRef.current?.scrollTo({ top: 0, behavior: "smooth" });
    } finally {
      setReorderingId(null);
    }
  };

  const handleShareGroupCart = async () => {
    if (!cart.restaurant) return;
    setGroupError(null);
    try {
      const created = await createGroupCart(token, cart.restaurant.id);
      let latest = created;
      for (const item of cart.items) {
        latest = await addGroupCartItem(token, created.code, item.dish_id, item.quantity);
      }
      onGroupCartChange(latest);
      window.history.replaceState({}, "", `/group/${latest.code}`);
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not create group cart");
    }
  };

  const handleJoinGroupCart = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = joinCode.trim().toUpperCase();
    if (!cleaned) return;
    setGroupError(null);
    try {
      const joined = await joinGroupCart(token, cleaned);
      onGroupCartChange(joined);
      setJoinCode("");
      window.history.replaceState({}, "", `/group/${joined.code}`);
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Group cart not found");
    }
  };

  const handleAddGroupDish = async (dishId: string) => {
    if (!groupCart || groupCart.status === "ORDERED") return;
    setGroupError(null);
    try {
      const updated = await addGroupCartItem(token, groupCart.code, dishId, 1);
      onGroupCartChange(updated);
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not add dish");
    }
  };

  const handleDecrementGroupDish = async (dishId: string, currentQty: number) => {
    if (!groupCart || groupCart.status === "ORDERED") return;
    setGroupError(null);
    try {
      if (currentQty <= 1) {
        const updated = await addGroupCartItem(token, groupCart.code, dishId, 0);
        onGroupCartChange(updated);
      } else {
        await addGroupCartItem(token, groupCart.code, dishId, 0);
        const updated = await addGroupCartItem(token, groupCart.code, dishId, currentQty - 1);
        onGroupCartChange(updated);
      }
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not update dish quantity");
    }
  };

  const handleRemoveGroupDish = async (dishId: string) => {
    if (!groupCart || groupCart.status === "ORDERED") return;
    setGroupError(null);
    try {
      const updated = await addGroupCartItem(token, groupCart.code, dishId, 0);
      onGroupCartChange(updated);
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not remove dish");
    }
  };

  const handleToggleReady = async () => {
    if (!groupCart || groupCart.status === "ORDERED") return;
    setGroupError(null);
    const me = groupCart.members.find((m) => m.user_id === user.id);
    const nextReady = !(me?.is_ready ?? false);
    try {
      const updated = await setGroupCartReady(token, groupCart.code, nextReady);
      onGroupCartChange(updated);
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not update ready status");
    }
  };

  const handleSyncGroupAndPreview = async () => {
    if (!groupCart || groupCart.status === "ORDERED") return;
    if (groupCart.host_user_id !== user.id) return;
    setGroupError(null);
    try {
      const syncedCart = await syncGroupCartToCart(token, groupCart.code);
      onCartChange(syncedCart);
      onQuickPreviewInChat();
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not sync group cart");
    }
  };

  const copyGroupCode = () => {
    if (!groupCart) return;
    navigator.clipboard?.writeText(groupCart.code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const isGroupOrdered = groupCart?.status === "ORDERED";
  const isGroupHost = groupCart?.host_user_id === user.id;
  const hostName =
    groupCart?.members.find((m) => m.user_id === groupCart.host_user_id)?.name ?? "Host";
  const readyCount = groupCart?.members.filter((m) => m.is_ready).length ?? 0;

  const currentStepIdx = activeOrder ? ORDER_STEPS.indexOf(activeOrder.status) : -1;
  const canCancel =
    activeOrder !== null &&
    (activeOrder.status === "PLACED" || activeOrder.status === "ACCEPTED");

  return (
    <div
      ref={panelRef}
      className="flex flex-col gap-4 h-full overflow-y-auto scrollbar-thin pr-0.5"
    >
      {/* Live Cart Card */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-xl bg-orange-100 text-orange-600 flex items-center justify-center">
              <ShoppingBag className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">Your Cart</h3>
              <p className="text-[11px] text-slate-500">
                {cart.restaurant ? cart.restaurant.name : "Empty — ask Genie to add dishes"}
              </p>
            </div>
          </div>

          {cart.items.length > 0 && (
            <button
              type="button"
              onClick={handleClearCart}
              className="text-xs text-slate-400 hover:text-rose-600 inline-flex items-center gap-1 transition"
              title="Clear cart"
            >
              <Trash2 className="w-3.5 h-3.5" />
              Clear
            </button>
          )}
        </div>

        {/* Allergen & Diet Safe Badge */}
        <div className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-50 border border-emerald-200/80 text-emerald-800 text-[11px] font-semibold">
          <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
          <span className="truncate">
            Guardrails active: {user.diet.toUpperCase()}
            {user.allergens.length > 0 ? ` · No ${user.allergens.join(", ")}` : " · Allergen-safe"}
          </span>
        </div>

        {cart.items.length === 0 ? (
          <div className="text-center py-6 text-xs text-slate-400 border border-dashed border-slate-200 rounded-xl">
            Items added by Genie appear here live.
          </div>
        ) : (
          <>
            <div className="divide-y divide-slate-100">
              {cart.items.map((item) => (
                <div key={item.dish_id} className="py-2.5 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-slate-800 truncate">
                      {item.name}
                    </div>
                    <div className="text-[11px] text-slate-500">₹{item.price} each</div>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <div className="inline-flex items-center rounded-lg border border-slate-200 bg-slate-50">
                      <button
                        type="button"
                        disabled={busyDishId === item.dish_id}
                        onClick={() => handleDecrement(item.dish_id, item.quantity)}
                        className="p-1 hover:bg-slate-200/70 text-slate-700 rounded-l-lg disabled:opacity-40"
                        aria-label="Decrease quantity"
                      >
                        <Minus className="w-3 h-3" />
                      </button>
                      <span className="px-2 text-xs font-bold text-slate-900">
                        {item.quantity}
                      </span>
                      <button
                        type="button"
                        disabled={busyDishId === item.dish_id}
                        onClick={() => handleIncrement(item.dish_id)}
                        className="p-1 hover:bg-slate-200/70 text-slate-700 rounded-r-lg disabled:opacity-40"
                        aria-label="Increase quantity"
                      >
                        <Plus className="w-3 h-3" />
                      </button>
                    </div>
                    <span className="text-xs font-bold text-slate-900 w-12 text-right">
                      ₹{item.line_total}
                    </span>
                  </div>
                </div>
              ))}
            </div>

            <div className="pt-2 border-t border-slate-100 space-y-1 text-xs">
              <div className="flex justify-between text-slate-600">
                <span>Subtotal</span>
                <span>₹{cart.subtotal}</span>
              </div>
              <div className="flex justify-between text-slate-600">
                <span>Delivery Fee</span>
                <span>₹{cart.delivery_fee}</span>
              </div>
              <div className="flex justify-between font-bold text-slate-900 text-sm pt-1">
                <span>Total</span>
                <span>₹{cart.total_amount}</span>
              </div>
              {cart.eta_minutes > 0 && (
                <div className="flex items-center gap-1 text-[11px] text-orange-600 font-medium pt-0.5">
                  <Clock className="w-3.5 h-3.5" />
                  Estimated delivery in ~{cart.eta_minutes} mins
                </div>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2 pt-1">
              <button
                type="button"
                onClick={onQuickPreviewInChat}
                className="px-3 py-2 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-semibold transition"
              >
                Preview Order
              </button>
              <button
                type="button"
                onClick={handleShareGroupCart}
                className="inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 text-slate-800 text-xs font-semibold transition"
              >
                <Share2 className="w-3.5 h-3.5" />
                Share Group
              </button>
            </div>
          </>
        )}
      </div>

      {/* Group Order Share Card */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
              <Users className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">Group Order</h3>
              <p className="text-[11px] text-slate-500">Order together via shareable code</p>
            </div>
          </div>
          {groupCart &&
            (isGroupOrdered ? (
              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-emerald-100 text-emerald-700 text-[11px] font-bold">
                <Check className="w-3 h-3" />
                Ordered
              </span>
            ) : (
              <button
                type="button"
                onClick={copyGroupCode}
                title="Copy Group ID"
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-[11px] font-semibold"
              >
                {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                {copied ? "Copied!" : groupCart.code}
              </button>
            ))}
        </div>

        {!groupCart ? (
          <form onSubmit={handleJoinGroupCart} className="flex gap-2">
            <input
              type="text"
              value={joinCode}
              onChange={(e) => setJoinCode(e.target.value)}
              placeholder="Enter code (e.g., GRP-AB12CD)"
              className="flex-1 px-3 py-1.5 rounded-xl border border-slate-200 text-xs focus:outline-none focus:ring-2 focus:ring-indigo-400"
            />
            <button
              type="submit"
              className="px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold"
            >
              Join
            </button>
          </form>
        ) : (
          <div className="space-y-2.5 text-xs">
            <div className="flex items-center justify-between text-slate-600">
              <span className="font-semibold text-slate-800">{groupCart.restaurant_name}</span>
              <span className="text-[11px]">
                {groupCart.members.length} member(s)
                {!isGroupOrdered && ` · ${readyCount}/${groupCart.members.length} ready`}
              </span>
            </div>

            {/* Member list with Host badge, personal subtotal, and Ready status */}
            <div className="flex flex-wrap gap-1.5">
              {groupCart.members.map((m) => {
                const isMemberHost = m.user_id === groupCart.host_user_id;
                const share = memberSubtotals[m.user_id] ?? 0;
                return (
                  <span
                    key={m.user_id}
                    className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
                      isGroupOrdered || m.is_ready
                        ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                        : "bg-indigo-50 text-indigo-700 border-indigo-200"
                    }`}
                  >
                    {isMemberHost && <Crown className="w-3 h-3 text-amber-500" />}
                    {(isGroupOrdered || m.is_ready) && (
                      <Check className="w-3 h-3 text-emerald-600" />
                    )}
                    {m.name}
                    {share > 0 && <span className="opacity-80">· ₹{share}</span>}
                    <span className="opacity-75">
                      {isGroupOrdered ? "· Ordered" : m.is_ready ? "· Ready" : "· Adding..."}
                    </span>
                  </span>
                );
              })}
            </div>

            {groupCart.items.length > 0 && (
              <div className="bg-slate-50 rounded-xl p-2.5 space-y-1.5">
                {groupCart.items.map((item, idx) => (
                  <div
                    key={`${item.user_id}-${item.dish_id}-${idx}`}
                    className="flex items-center justify-between gap-2"
                  >
                    <span className="truncate text-slate-700">
                      {item.quantity}x {item.name}{" "}
                      <span className="text-slate-400">({item.user_name})</span>
                    </span>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {!isGroupOrdered && item.user_id === user.id && (
                        <div className="inline-flex items-center rounded-md border border-slate-200 bg-white">
                          <button
                            type="button"
                            onClick={() => handleDecrementGroupDish(item.dish_id, item.quantity)}
                            className="p-0.5 hover:bg-slate-100 text-slate-600 rounded-l-md"
                            aria-label="Decrease group item quantity"
                          >
                            <Minus className="w-2.5 h-2.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => handleAddGroupDish(item.dish_id)}
                            className="p-0.5 hover:bg-slate-100 text-slate-600 rounded-r-md"
                            aria-label="Increase group item quantity"
                          >
                            <Plus className="w-2.5 h-2.5" />
                          </button>
                        </div>
                      )}
                      <span className="font-semibold text-slate-900">₹{item.line_total}</span>
                      {!isGroupOrdered && item.user_id === user.id && (
                        <button
                          type="button"
                          onClick={() => handleRemoveGroupDish(item.dish_id)}
                          className="text-rose-500 hover:text-rose-700"
                          title="Remove my item"
                        >
                          <Trash2 className="w-3 h-3" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
                <div className="pt-1 border-t border-slate-200 flex justify-between font-bold text-slate-900">
                  <span>Group Total (incl. ₹{groupCart.delivery_fee} fee)</span>
                  <span>₹{groupCart.total_amount}</span>
                </div>
              </div>
            )}

            {isGroupOrdered ? (
              <div className="flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-700 text-xs font-semibold">
                <Check className="w-4 h-4 text-emerald-600 shrink-0" />
                <span>
                  Ordered{groupCart.order_id ? ` · ${groupCart.order_id}` : ""} — Track live below
                </span>
              </div>
            ) : (
              <>
                {/* Member role notice: only the host who shared the code can finalize & place the order */}
                {!isGroupHost && (
                  <div className="px-2.5 py-1.5 rounded-lg bg-indigo-50/70 border border-indigo-100 text-[11px] text-indigo-700">
                    Add your dishes below and click <strong>Mark Ready</strong>. Only{" "}
                    <strong>{hostName}</strong> (Host) can finalize & place the order.
                  </div>
                )}

                {/* Ready toggle for every member + Host-only Order Group Cart button */}
                <div className="flex gap-2">
                  {(() => {
                    const isMeReady =
                      groupCart.members.find((m) => m.user_id === user.id)?.is_ready ?? false;
                    return (
                      <button
                        type="button"
                        onClick={handleToggleReady}
                        className={`flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold transition ${
                          isMeReady
                            ? "bg-emerald-600 hover:bg-emerald-700 text-white"
                            : "bg-slate-100 hover:bg-emerald-50 text-slate-800 border border-slate-200"
                        }`}
                      >
                        <Check className="w-3.5 h-3.5" />
                        {isMeReady ? "Ready ✓" : "Mark Ready"}
                      </button>
                    );
                  })()}

                  {isGroupHost && groupCart.items.length > 0 && (
                    <button
                      type="button"
                      onClick={handleSyncGroupAndPreview}
                      className={`flex-1 px-3 py-1.5 rounded-xl text-white text-xs font-semibold transition ${
                        groupCart.all_ready
                          ? "bg-emerald-600 hover:bg-emerald-700 shadow-xs"
                          : "bg-orange-500 hover:bg-orange-600"
                      }`}
                    >
                      {groupCart.all_ready ? "Order Group Cart ✓" : "Sync & Preview"}
                    </button>
                  )}
                </div>

                {/* Searchable full safe menu + Quick-add dishes */}
                {groupMenu.length > 0 && (
                  <div className="space-y-2 pt-1">
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2 pointer-events-none" />
                      <input
                        type="text"
                        value={groupSearch}
                        onChange={(e) => setGroupSearch(e.target.value)}
                        placeholder={`Search ${groupMenu.length} safe dishes in ${groupCart.restaurant_name}...`}
                        className="w-full pl-8 pr-7 py-1.5 rounded-xl border border-slate-200 bg-slate-50/70 focus:bg-white text-[11px] focus:outline-none focus:ring-2 focus:ring-indigo-400"
                      />
                      {groupSearch && (
                        <button
                          type="button"
                          onClick={() => setGroupSearch("")}
                          className="absolute right-2 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-600"
                          aria-label="Clear dish search"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>

                    <div className="text-[11px] font-semibold text-slate-500">
                      {groupSearch.trim()
                        ? `Matching dishes (${filteredGroupMenu.length}):`
                        : `Quick-add safe dishes (${Math.min(6, groupMenu.length)} of ${groupMenu.length}):`}
                    </div>

                    {filteredGroupMenu.length === 0 ? (
                      <div className="text-[11px] text-slate-400 py-2 text-center border border-dashed border-slate-200 rounded-lg">
                        No safe dishes match "{groupSearch}".
                      </div>
                    ) : (
                      <div className="flex flex-wrap gap-1.5 max-h-40 overflow-y-auto scrollbar-thin pr-0.5">
                        {filteredGroupMenu.map((dish) => (
                          <button
                            key={dish.id}
                            type="button"
                            onClick={() => handleAddGroupDish(dish.id)}
                            className="px-2.5 py-1 rounded-lg bg-white border border-slate-200 hover:border-indigo-300 hover:bg-indigo-50 text-[11px] font-medium text-slate-700 transition"
                          >
                            + {dish.name} (₹{dish.price})
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}
          </div>
        )}

        {groupError && (
          <div className="text-[11px] text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-2.5 py-1.5">
            {groupError}
          </div>
        )}
      </div>

      {/* Live Order Tracker Card (G3) */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-xl bg-emerald-100 text-emerald-700 flex items-center justify-center">
              <Package className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">Live Order Tracker</h3>
              <p className="text-[11px] text-slate-500">
                {activeOrder ? activeOrder.order_id : "No active order yet"}
              </p>
            </div>
          </div>

          {activeOrder && (
            <span
              className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold ${
                activeOrder.status === "CANCELLED"
                  ? "bg-rose-100 text-rose-700"
                  : activeOrder.status === "DELIVERED"
                  ? "bg-emerald-100 text-emerald-700"
                  : "bg-orange-100 text-orange-700"
              }`}
            >
              {STATUS_LABELS[activeOrder.status] ?? activeOrder.status}
            </span>
          )}
        </div>

        {!activeOrder ? (
          <div className="text-center py-5 text-xs text-slate-400 border border-dashed border-slate-200 rounded-xl">
            Confirm an order with Genie to track live kitchen & delivery stages.
          </div>
        ) : (
          <div className="space-y-3">
            <div className="text-xs text-slate-600 space-y-1">
              <div className="flex items-center gap-1.5 font-semibold text-slate-900">
                <span>
                  {activeOrder.restaurant_name || activeOrder.restaurant_id} · ₹
                  {activeOrder.total_amount}
                </span>
                {activeOrder.is_group_order && (
                  <span className="px-1.5 py-0.5 rounded-md bg-indigo-50 text-indigo-700 border border-indigo-200 text-[10px] font-semibold">
                    Group
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1 text-[11px] text-slate-500">
                <MapPin className="w-3.5 h-3.5 text-orange-500 shrink-0" />
                <span className="truncate">{activeOrder.delivery_address}</span>
              </div>
            </div>

            {activeOrder.status === "CANCELLED" ? (
              <div className="flex items-center gap-2 p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs font-semibold">
                <XCircle className="w-4 h-4 shrink-0" />
                This order has been cancelled.
              </div>
            ) : (
              <div className="space-y-2 pt-1">
                {ORDER_STEPS.map((step, idx) => {
                  const completed = idx < currentStepIdx || activeOrder.status === "DELIVERED";
                  const active = idx === currentStepIdx && activeOrder.status !== "DELIVERED";
                  return (
                    <div key={step} className="flex items-center gap-2.5">
                      <div
                        className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] font-bold shrink-0 transition ${
                          completed
                            ? "bg-emerald-500 text-white"
                            : active
                            ? "bg-orange-500 text-white ring-4 ring-orange-100 animate-pulse"
                            : "bg-slate-100 text-slate-400"
                        }`}
                      >
                        {completed ? <Check className="w-3 h-3" /> : idx + 1}
                      </div>
                      <span
                        className={`text-xs ${
                          completed || active
                            ? "font-semibold text-slate-900"
                            : "text-slate-400"
                        }`}
                      >
                        {STATUS_LABELS[step]}
                      </span>
                    </div>
                  );
                })}
              </div>
            )}

            {canCancel && (
              <button
                type="button"
                disabled={cancelling}
                onClick={handleCancelOrder}
                className="w-full py-2 rounded-xl border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-semibold transition disabled:opacity-50"
              >
                {cancelling ? "Cancelling..." : "Cancel Order"}
              </button>
            )}
          </div>
        )}
      </div>

      {/* Order History Card (Personal + Group Orders with Reorder) */}
      <div className="bg-white rounded-2xl border border-slate-200/80 shadow-sm p-4 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="w-8 h-8 rounded-xl bg-amber-100 text-amber-700 flex items-center justify-center">
              <History className="w-4 h-4" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-900">Order History</h3>
              <p className="text-[11px] text-slate-500">
                Personal & group orders ({orders.length})
              </p>
            </div>
          </div>
        </div>

        {orders.length === 0 ? (
          <div className="text-center py-5 text-xs text-slate-400 border border-dashed border-slate-200 rounded-xl">
            Your past personal and group orders will appear here.
          </div>
        ) : (
          <div className="space-y-2.5 max-h-72 overflow-y-auto scrollbar-thin pr-0.5">
            {orders.map((order) => (
              <div
                key={order.order_id}
                className="p-3 rounded-xl border border-slate-200/80 bg-slate-50/60 space-y-2 text-xs"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="font-bold text-slate-900 truncate">
                        {order.restaurant_name || order.restaurant_id}
                      </span>
                      <span
                        className={`px-1.5 py-0.5 rounded-md text-[10px] font-semibold border ${
                          order.is_group_order
                            ? "bg-indigo-50 text-indigo-700 border-indigo-200"
                            : "bg-slate-100 text-slate-600 border-slate-200"
                        }`}
                      >
                        {order.is_group_order ? "Group Order" : "Personal"}
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-500 mt-0.5">
                      {order.order_id} · ₹{order.total_amount}
                    </div>
                  </div>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-bold shrink-0 ${
                      order.status === "CANCELLED"
                        ? "bg-rose-100 text-rose-700"
                        : order.status === "DELIVERED"
                        ? "bg-emerald-100 text-emerald-700"
                        : "bg-orange-100 text-orange-700"
                    }`}
                  >
                    {STATUS_LABELS[order.status] ?? order.status}
                  </span>
                </div>

                {order.items.length > 0 && (
                  <div className="text-[11px] text-slate-600 line-clamp-2">
                    {order.items.map((it) => `${it.quantity}x ${it.name}`).join(", ")}
                  </div>
                )}

                <button
                  type="button"
                  disabled={reorderingId === order.order_id || order.items.length === 0}
                  onClick={() => handleReorder(order)}
                  className="w-full inline-flex items-center justify-center gap-1.5 py-1.5 rounded-lg bg-orange-50 hover:bg-orange-100 text-orange-700 border border-orange-200 text-xs font-semibold transition disabled:opacity-50"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  {reorderingId === order.order_id ? "Adding to cart..." : "Reorder"}
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};