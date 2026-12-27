import React, { useEffect, useState } from "react";
import {
  Check,
  Clock,
  Copy,
  MapPin,
  Minus,
  Package,
  Plus,
  Share2,
  ShieldCheck,
  ShoppingBag,
  Trash2,
  Users,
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
  activeOrder: OrderState | null;
  groupCart: GroupCartState | null;
  onCartChange: (cart: CartState) => void;
  onOrderChange: (order: OrderState) => void;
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
  activeOrder,
  groupCart,
  onCartChange,
  onOrderChange,
  onGroupCartChange,
  onQuickPreviewInChat,
}) => {
  const [busyDishId, setBusyDishId] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const [joinCode, setJoinCode] = useState("");
  const [groupMenu, setGroupMenu] = useState<MenuDish[]>([]);
  const [groupError, setGroupError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

 useEffect(() => {
    if (!groupCart) {
      setGroupMenu([]);
      return;
    }
    let cancelled = false;
    getRestaurantMenu(token, groupCart.restaurant_id)
      .then((res) => {
        if (!cancelled) {
          setGroupMenu(res.dishes.filter((d) => d.is_safe_for_user).slice(0, 6));
        }
      })
      .catch(() => {
        if (!cancelled) setGroupMenu([]);
      });
    return () => {
      cancelled = true;
    };
  }, [groupCart?.restaurant_id, token]);

  // Live-sync shared group cart every 3s so all members see new joins & items
  useEffect(() => {
    if (!groupCart?.code) return;
    let cancelled = false;
    const code = groupCart.code;

    const syncGroupCart = async () => {
      try {
        const latest = await getGroupCart(token, code);
        if (!cancelled) {
          onGroupCartChange(latest);
        }
      } catch {
        // ignore transient poll errors
      }
    };

    const intervalId = window.setInterval(syncGroupCart, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(intervalId);
    };
  }, [groupCart?.code, token, onGroupCartChange]);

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
    if (!groupCart) return;
    setGroupError(null);
    try {
      const updated = await addGroupCartItem(token, groupCart.code, dishId, 1);
      onGroupCartChange(updated);
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not add dish");
    }
  };

  const handleRemoveGroupDish = async (dishId: string) => {
    if (!groupCart) return;
    setGroupError(null);
    try {
      const updated = await addGroupCartItem(token, groupCart.code, dishId, 0);
      onGroupCartChange(updated);
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not remove dish");
    }
  };

  const handleToggleReady = async () => {
    if (!groupCart) return;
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
    if (!groupCart) return;
    setGroupError(null);
    try {
      const syncedCart = await syncGroupCartToCart(token, groupCart.code);
      onCartChange(syncedCart);
      onQuickPreviewInChat();
    } catch (err) {
      setGroupError(err instanceof Error ? err.message : "Could not sync group cart");
    }
  };

  const copyGroupLink = () => {
    if (!groupCart) return;
    const shareUrl = `${window.location.origin}/group/${groupCart.code}`;
    navigator.clipboard?.writeText(shareUrl);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  const currentStepIdx = activeOrder ? ORDER_STEPS.indexOf(activeOrder.status) : -1;
  const canCancel =
    activeOrder !== null &&
    (activeOrder.status === "PLACED" || activeOrder.status === "ACCEPTED");

  return (
    <div className="flex flex-col gap-4 h-full overflow-y-auto scrollbar-thin pr-0.5">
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

      {/* Group Order Share Card (Bonus) */}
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
          {groupCart && (
            <button
              type="button"
              onClick={copyGroupLink}
              className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-indigo-50 hover:bg-indigo-100 text-indigo-700 text-[11px] font-semibold"
            >
              {copied ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
              {copied ? "Copied!" : groupCart.code}
            </button>
          )}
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
              <span>{groupCart.members.length} member(s)</span>
            </div>

            {/* Member list with green ✓ Ready status visible to ALL linked members */}
            <div className="flex flex-wrap gap-1.5">
              {groupCart.members.map((m) => (
                <span
                  key={m.user_id}
                  className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold border ${
                    m.is_ready
                      ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                      : "bg-indigo-50 text-indigo-700 border-indigo-200"
                  }`}
                >
                  {m.is_ready && <Check className="w-3 h-3 text-emerald-600" />}
                  {m.name}
                  <span className="opacity-75">
                    {m.is_ready ? "· Ready" : "· Adding..."}
                  </span>
                </span>
              ))}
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
                      <span className="font-semibold text-slate-900">₹{item.line_total}</span>
                      {item.user_id === user.id && (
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

            {/* Ready toggle for every member + Sync & Preview button */}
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

              {groupCart.host_user_id === user.id && groupCart.items.length > 0 && (
                <button
                  type="button"
                  onClick={handleSyncGroupAndPreview}
                  className="flex-1 px-3 py-1.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-xs font-semibold transition"
                >
                  {groupCart.all_ready ? "Order Group Cart ✓" : "Sync & Preview"}
                </button>
              )}
            </div>

            {groupMenu.length > 0 && (
              <div>
                <div className="text-[11px] font-semibold text-slate-500 mb-1.5">
                  Quick-add safe dishes to group cart:
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {groupMenu.map((dish) => (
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
              </div>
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
              <div className="font-semibold text-slate-900">
                {activeOrder.restaurant_name || activeOrder.restaurant_id} · ₹
                {activeOrder.total_amount}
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
    </div>
  );
};
