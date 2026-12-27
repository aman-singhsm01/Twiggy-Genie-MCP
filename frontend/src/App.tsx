import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  LogOut,
  MapPin,
  PlusCircle,
  ShieldCheck,
  User as UserIcon,
} from "lucide-react";
import { AuthModal } from "./components/AuthModal";
import { CartAndTrackerPanel } from "./components/CartAndTrackerPanel";
import { ChatPanel } from "./components/ChatPanel";
import { ProfileDrawer } from "./components/ProfileDrawer";
import { TwiggyLogo } from "./components/TwiggyLogo";
import {
  getCart,
  getMe,
  joinGroupCart,
  listOrders,
  streamChat,
  streamOrderStatus,
} from "./lib/api";
import type {
  CartState,
  ChatMessage,
  GroupCartState,
  OrderState,
  ToolTraceItem,
  UserProfile,
} from "./types";

const EMPTY_CART: CartState = {
  restaurant: null,
  items: [],
  subtotal: 0,
  delivery_fee: 0,
  total_amount: 0,
  eta_minutes: 0,
};

const STORAGE_TOKEN_KEY = "twiggy_genie_token";

function makeId(prefix: string): string {
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function getGroupCodeFromPath(): string | null {
  const match = window.location.pathname.match(/^\/group\/([A-Za-z0-9-]+)$/);
  return match ? match[1].toUpperCase() : null;
}

export function App() {
  const [token, setToken] = useState<string | null>(() =>
    localStorage.getItem(STORAGE_TOKEN_KEY)
  );
  const [user, setUser] = useState<UserProfile | null>(null);
  const [bootstrapping, setBootstrapping] = useState(Boolean(token));

  const [profileOpen, setProfileOpen] = useState(false);
  const [threadId, setThreadId] = useState<string>(() => makeId("thread"));
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [isStreaming, setIsStreaming] = useState(false);
  const [voiceReplyEnabled, setVoiceReplyEnabled] = useState(false);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [cart, setCart] = useState<CartState>(EMPTY_CART);
  const [orders, setOrders] = useState<OrderState[]>([]);
  const [activeOrder, setActiveOrder] = useState<OrderState | null>(null);
  const [groupCart, setGroupCart] = useState<GroupCartState | null>(null);

  const lastAnnouncedStatusRef = useRef<Record<string, string>>({});
  const selectedVoiceRef = useRef<SpeechSynthesisVoice | null>(null);
  const voiceReplyEnabledRef = useRef(voiceReplyEnabled);
  const speechSessionRef = useRef(0);

  useEffect(() => {
    voiceReplyEnabledRef.current = voiceReplyEnabled;
  }, [voiceReplyEnabled]);

  useEffect(() => {
    if (!("speechSynthesis" in window)) return;

    const lockVoice = () => {
      if (selectedVoiceRef.current) return;
      const voices = window.speechSynthesis.getVoices();
      if (!voices.length) return;

      const preferredPatterns = [
        /neerja/i,
        /prabhat/i,
        /heera/i,
        /ravi/i,
        /google.*india/i,
        /en[-_]in/i,
      ];

      for (const pattern of preferredPatterns) {
        const match = voices.find(
          (v) => pattern.test(v.name) || pattern.test(v.lang)
        );
        if (match) {
          selectedVoiceRef.current = match;
          return;
        }
      }
      selectedVoiceRef.current =
        voices.find((v) => v.lang.toLowerCase().startsWith("en")) ?? voices[0];
    };

    lockVoice();
    window.speechSynthesis.addEventListener("voiceschanged", lockVoice);
    return () => {
      window.speechSynthesis.removeEventListener("voiceschanged", lockVoice);
    };
  }, []);

  const stopSpeaking = useCallback(() => {
    speechSessionRef.current += 1;
    if ("speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setIsSpeaking(false);
  }, []);

  const refreshOrders = useCallback(async () => {
    if (!token) return;
    try {
      const orderList = await listOrders(token);
      setOrders(orderList.orders);
      if (orderList.orders.length > 0) {
        const liveOrder = orderList.orders.find(
          (o) => o.status !== "DELIVERED" && o.status !== "CANCELLED"
        );
        setActiveOrder(liveOrder ?? orderList.orders[0]);
      }
    } catch {
      // ignore transient refresh errors
    }
  }, [token]);

  const hydrateSession = useCallback(async (authToken: string) => {
    try {
      const [me, initialCart, orderList] = await Promise.all([
        getMe(authToken),
        getCart(authToken),
        listOrders(authToken),
      ]);
      setUser(me);
      setCart(initialCart);
      setOrders(orderList.orders);
      if (orderList.orders.length > 0) {
        setActiveOrder(orderList.orders[0]);
      }

      const codeFromUrl = getGroupCodeFromPath();
      if (codeFromUrl) {
        try {
          const joined = await joinGroupCart(authToken, codeFromUrl);
          setGroupCart(joined);
        } catch {
          // ignore invalid/expired group code in URL
        }
      }
    } catch {
      localStorage.removeItem(STORAGE_TOKEN_KEY);
      setToken(null);
      setUser(null);
    } finally {
      setBootstrapping(false);
    }
  }, []);

  useEffect(() => {
    if (token && !user) {
      hydrateSession(token);
    } else {
      setBootstrapping(false);
    }
  }, [token, user, hydrateSession]);

  // Subscribe to SSE order status stream whenever activeOrder is non-terminal
  useEffect(() => {
    if (
      !token ||
      !activeOrder ||
      activeOrder.status === "DELIVERED" ||
      activeOrder.status === "CANCELLED"
    ) {
      return;
    }

    const controller = new AbortController();
    const orderId = activeOrder.order_id;
    lastAnnouncedStatusRef.current[orderId] =
      lastAnnouncedStatusRef.current[orderId] || activeOrder.status;

    streamOrderStatus(
      token,
      orderId,
      (evt) => {
        setActiveOrder((prev) =>
          prev && prev.order_id === evt.order_id
            ? {
                ...prev,
                status: evt.status,
                eta_minutes: evt.eta_minutes,
                updated_at: evt.updated_at,
              }
            : prev
        );
        setOrders((prev) =>
          prev.map((o) =>
            o.order_id === evt.order_id
              ? { ...o, status: evt.status, updated_at: evt.updated_at }
              : o
          )
        );

        if (evt.status === "DELIVERED" || evt.status === "CANCELLED") {
          setGroupCart((prev) => {
            if (prev && prev.order_id === evt.order_id) {
              window.history.replaceState({}, "", "/");
              return null;
            }
            return prev;
          });
          refreshOrders();
        }

        const prevStatus = lastAnnouncedStatusRef.current[evt.order_id];
        if (prevStatus !== evt.status) {
          lastAnnouncedStatusRef.current[evt.order_id] = evt.status;
          setMessages((prev) => [
            ...prev,
            {
              id: makeId("sys"),
              role: "system",
              content: `Order ${evt.order_id} is now ${evt.status.replace(/_/g, " ")}`,
              timestamp: new Date().toISOString(),
            },
          ]);
        }
      },
      controller.signal
    ).catch(() => {
      // ignore stream abort
    });

    return () => controller.abort();
  }, [token, activeOrder?.order_id, activeOrder?.status, refreshOrders]);

  const handleAuthenticated = (newToken: string, newUser: UserProfile) => {
    localStorage.setItem(STORAGE_TOKEN_KEY, newToken);
    setToken(newToken);
    setUser(newUser);
    setMessages([]);
    setThreadId(makeId("thread"));
    hydrateSession(newToken);
  };

  const handleLogout = () => {
    stopSpeaking();
    localStorage.removeItem(STORAGE_TOKEN_KEY);
    setToken(null);
    setUser(null);
    setCart(EMPTY_CART);
    setOrders([]);
    setActiveOrder(null);
    setGroupCart(null);
    setMessages([]);
  };

  const handleNewChat = () => {
    stopSpeaking();
    setMessages([]);
    setThreadId(makeId("thread"));
  };

  const cleanTextForSpeech = (raw: string): string => {
    return raw
      .replace(/```[\s\S]*?```/g, " ")
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
      .replace(/https?:\/\/\S+/g, " ")
      .replace(/₹\s?(\d[\d,]*)/g, "$1 rupees")
      .replace(/\p{Extended_Pictographic}/gu, " ")
      .replace(/[\u200D\uFE0E\uFE0F]/g, "")
      .replace(/[^A-Za-z0-9\s.,?!'\-]/g, " ")
      .replace(/[-]{2,}/g, " ")
      .replace(/\s+/g, " ")
      .trim();
  };

  const speakText = useCallback((text: string) => {
    if (!voiceReplyEnabledRef.current || !("speechSynthesis" in window)) return;
    const cleaned = cleanTextForSpeech(text);
    if (!cleaned) return;

    const mySession = ++speechSessionRef.current;
    window.speechSynthesis.cancel();

    window.setTimeout(() => {
      if (!voiceReplyEnabledRef.current || speechSessionRef.current !== mySession) {
        return;
      }

      const utterance = new SpeechSynthesisUtterance(cleaned);
      if (selectedVoiceRef.current) {
        utterance.voice = selectedVoiceRef.current;
        utterance.lang = selectedVoiceRef.current.lang;
      } else {
        utterance.lang = "en-IN";
      }
      utterance.rate = 0.98;
      utterance.pitch = 1.0;
      utterance.onstart = () => {
        if (speechSessionRef.current === mySession) setIsSpeaking(true);
      };
      utterance.onend = () => {
        if (speechSessionRef.current === mySession) setIsSpeaking(false);
      };
      utterance.onerror = () => {
        if (speechSessionRef.current === mySession) setIsSpeaking(false);
      };

      window.speechSynthesis.speak(utterance);
    }, 60);
  }, []);

  const handleSendMessage = async (text: string) => {
    stopSpeaking();
    if (!token || isStreaming) return;

    const userMsg: ChatMessage = {
      id: makeId("user"),
      role: "user",
      content: text,
      timestamp: new Date().toISOString(),
    };
    const assistantId = makeId("asst");
    const assistantPlaceholder: ChatMessage = {
      id: assistantId,
      role: "assistant",
      content: "",
      toolTraces: [],
      isStreaming: true,
      timestamp: new Date().toISOString(),
    };

    setMessages((prev) => [...prev, userMsg, assistantPlaceholder]);
    setIsStreaming(true);

    let streamedReply = "";

    try {
      await streamChat(token, text, threadId, {
        onToolStart: ({ tool, input }) => {
          const trace: ToolTraceItem = {
            id: makeId("tool"),
            tool,
            input,
            status: "running",
          };
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? { ...m, toolTraces: [...(m.toolTraces ?? []), trace] }
                : m
            )
          );
        },
        onToolEnd: ({ tool, output }) => {
          const isError =
            typeof output === "object" &&
            output !== null &&
            Boolean((output as { error?: boolean }).error);
          setMessages((prev) =>
            prev.map((m) => {
              if (m.id !== assistantId) return m;
              const traces = [...(m.toolTraces ?? [])];
              const idx = [...traces]
                .reverse()
                .findIndex((t) => t.tool === tool && t.status === "running");
              if (idx !== -1) {
                const realIdx = traces.length - 1 - idx;
                traces[realIdx] = {
                  ...traces[realIdx],
                  output,
                  status: isError ? "error" : "success",
                };
              }
              return { ...m, toolTraces: traces };
            })
          );
        },
        onToken: ({ text: tokenText }) => {
          streamedReply += tokenText;
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId ? { ...m, content: m.content + tokenText } : m
            )
          );
        },
        onCartUpdate: (updatedCart) => {
          setCart(updatedCart);
        },
        onOrderUpdate: (updatedOrder) => {
          setActiveOrder(updatedOrder);
          setOrders((prev) => {
            const exists = prev.some((o) => o.order_id === updatedOrder.order_id);
            return exists
              ? prev.map((o) =>
                  o.order_id === updatedOrder.order_id ? updatedOrder : o
                )
              : [updatedOrder, ...prev];
          });
          if (updatedOrder.is_group_order) {
            setGroupCart((prev) =>
              prev
                ? { ...prev, status: "ORDERED", order_id: updatedOrder.order_id }
                : prev
            );
          }
        },
        onDone: ({ reply }) => {
          const finalText = streamedReply.trim() || (reply || "").trim();
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? { ...m, content: finalText, isStreaming: false }
                : m
            )
          );
          if (finalText) speakText(finalText);
        },
        onError: (errMsg) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantId
                ? {
                    ...m,
                    content: m.content || `Sorry, something went wrong: ${errMsg}`,
                    isStreaming: false,
                  }
                : m
            )
          );
        },
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Connection error";
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantId
            ? { ...m, content: `Error: ${msg}`, isStreaming: false }
            : m
        )
      );
    } finally {
      setIsStreaming(false);
    }
  };

  if (bootstrapping) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-stone-50 text-slate-600 text-sm">
        Loading Twiggy Genie...
      </div>
    );
  }

  if (!token || !user) {
    return <AuthModal onAuthenticated={handleAuthenticated} />;
  }

  return (
    <div className="h-screen flex flex-col bg-[radial-gradient(ellipse_at_top_left,_#fff7ed_0%,_#f5f5f4_45%,_#fafaf9_100%)] overflow-hidden">
      {/* Top Navigation Bar */}
      <header className="bg-slate-950 text-white border-b border-orange-500/20 px-4 lg:px-6 py-3 flex items-center justify-between gap-4 shrink-0 shadow-md">
        <div className="flex items-center gap-3 min-w-0">
          <TwiggyLogo className="w-10 h-10 shrink-0 drop-shadow" />
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="text-base font-extrabold tracking-tight bg-gradient-to-r from-amber-200 via-orange-300 to-rose-300 bg-clip-text text-transparent">
                Twiggy Genie
              </h1>
              <span className="hidden sm:inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full bg-orange-500/20 border border-orange-400/30 text-orange-200 text-[11px] font-semibold">
                <MapPin className="w-3 h-3" />
                {user.city}
              </span>
            </div>
            <p className="text-[11px] text-slate-400 truncate">
              {user.address || `${user.city} City Center`}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <div className="hidden md:flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-400/30 text-emerald-200 text-xs font-semibold">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
            {user.diet.toUpperCase()}
            {user.allergens.length > 0 && (
              <span className="text-rose-300">· No {user.allergens.join(", ")}</span>
            )}
          </div>

          <button
            type="button"
            onClick={handleNewChat}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-white/10 hover:bg-white/20 text-slate-100 text-xs font-semibold transition"
          >
            <PlusCircle className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">New Chat</span>
          </button>

          <button
            type="button"
            onClick={() => setProfileOpen(true)}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-orange-500/20 hover:bg-orange-500/30 text-orange-200 text-xs font-semibold border border-orange-400/30 transition"
          >
            <UserIcon className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">{user.name.split(" ")[0]}</span>
          </button>

          <button
            type="button"
            onClick={handleLogout}
            title="Sign out"
            className="p-2 rounded-xl text-slate-400 hover:text-rose-300 hover:bg-rose-500/15 transition"
          >
            <LogOut className="w-4 h-4" />
          </button>
        </div>
      </header>

      {/* Main 2-Column Workspace */}
      <main className="flex-1 min-h-0 max-w-7xl w-full mx-auto p-3 lg:p-4 grid grid-cols-1 lg:grid-cols-12 gap-4">
        <section className="lg:col-span-8 min-h-0 h-full">
          <ChatPanel
            user={user}
            messages={messages}
            pastOrders={orders}
            isStreaming={isStreaming}
            isSpeaking={isSpeaking}
            voiceReplyEnabled={voiceReplyEnabled}
            onToggleVoiceReply={() => {
              if (voiceReplyEnabled) stopSpeaking();
              setVoiceReplyEnabled((v) => !v);
            }}
            onStopSpeaking={stopSpeaking}
            onSendMessage={handleSendMessage}
          />
        </section>

        <aside className="lg:col-span-4 min-h-0 h-full">
          <CartAndTrackerPanel
            token={token}
            user={user}
            cart={cart}
            orders={orders}
            activeOrder={activeOrder}
            groupCart={groupCart}
            onCartChange={setCart}
            onOrderChange={(updated) => {
              setActiveOrder(updated);
              setOrders((prev) =>
                prev.map((o) => (o.order_id === updated.order_id ? updated : o))
              );
              if (updated.status === "CANCELLED") {
                setGroupCart((prev) => {
                  if (prev && prev.order_id === updated.order_id) {
                    window.history.replaceState({}, "", "/");
                    return null;
                  }
                  return prev;
                });
              }
            }}
            onRefreshOrders={refreshOrders}
            onGroupCartChange={setGroupCart}
            onQuickPreviewInChat={() =>
              handleSendMessage(
                "I updated my cart — please check view_cart and preview_order with the latest items."
              )
            }
          />
        </aside>
      </main>

      <ProfileDrawer
        open={profileOpen}
        token={token}
        user={user}
        onClose={() => setProfileOpen(false)}
        onUpdated={(updatedUser) => setUser(updatedUser)}
      />
    </div>
  );
}

export default App;