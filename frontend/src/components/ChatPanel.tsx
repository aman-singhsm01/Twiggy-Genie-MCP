import React, { useEffect, useRef, useState } from "react";
import {
  Bot,
  History,
  Mic,
  MicOff,
  Send,
  Sparkles,
  Square,
  User,
  Volume2,
  VolumeX,
} from "lucide-react";
import type { ChatMessage, OrderState, UserProfile } from "../types";
import { FormattedMessage } from "./FormattedMessage";
import { ToolTraceCard } from "./ToolTraceCard";
import { TwiggyLogo } from "./TwiggyLogo";

interface ChatPanelProps {
  user: UserProfile;
  messages: ChatMessage[];
  pastOrders: OrderState[];
  isStreaming: boolean;
  isSpeaking: boolean;
  voiceReplyEnabled: boolean;
  onToggleVoiceReply: () => void;
  onStopSpeaking: () => void;
  onSendMessage: (text: string) => void;
}

interface SpeechRecognitionAlternativeLike {
  transcript: string;
}

interface SpeechRecognitionResultLike {
  0: SpeechRecognitionAlternativeLike;
}

interface SpeechRecognitionEventLike {
  results: ArrayLike<SpeechRecognitionResultLike>;
}

interface SpeechRecognitionErrorEventLike {
  error: string;
}

interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  maxAlternatives: number;
  start: () => void;
  stop: () => void;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
}
function getTimeOfDayGreeting(): { greeting: string; suggestion: string } {
  const hour = new Date().getHours();
  if (hour >= 5 && hour < 11) {
    return {
      greeting: "Good morning",
      suggestion: "Craving hot masala dosa, fluffy idlis, or filter coffee for breakfast?",
    };
  }
  if (hour >= 11 && hour < 15) {
    return {
      greeting: "Good afternoon",
      suggestion: "How about a filling thali, biryani, or quick lunch bowl?",
    };
  }
  if (hour >= 15 && hour < 19) {
    return {
      greeting: "Good evening",
      suggestion: "Perfect time for crispy chaat, street food, or evening snacks!",
    };
  }
  if (hour >= 19 && hour < 23) {
    return {
      greeting: "Good evening",
      suggestion: "Let's plan dinner — spicy curries, tandoor, biryani, or comfort meals?",
    };
  }
  return {
    greeting: "Late-night cravings?",
    suggestion: "I can find open kitchens delivering quick bites right now.",
  };
}

export const ChatPanel: React.FC<ChatPanelProps> = ({
  user,
  messages,
  pastOrders,
  isStreaming,
  isSpeaking,
  voiceReplyEnabled,
  onToggleVoiceReply,
  onStopSpeaking,
  onSendMessage,
}) => {
  const [input, setInput] = useState("");
  const [isListening, setIsListening] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const baseInputRef = useRef<string>("");
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
    };
  }, []);

  const { greeting, suggestion } = getTimeOfDayGreeting();
  const latestOrder = pastOrders[0];

  const samplePrompts = [
    `Find top-rated ${user.diet === "jain" ? "Jain" : user.diet === "veg" ? "veg" : "spicy"} food in ${user.city} under ₹${user.default_budget}`,
    `Bhai kuch mast spicy ${user.diet === "nonveg" ? "biryani" : "veg"} bhejo ${Math.min(user.default_budget, 400)} ke andar`,
    "Show me quick dinner options under 35 mins",
    "Preview my order",
  ];

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onStopSpeaking();
    if (isListening) {
      recognitionRef.current?.stop();
      setIsListening(false);
    }
    const trimmed = input.trim();
    if (!trimmed || isStreaming) return;
    setInput("");
    onSendMessage(trimmed);
  };

const toggleVoiceInput = async () => {
    setVoiceError(null);
    onStopSpeaking();

    if (isListening) {
      recognitionRef.current?.stop();
      setIsListening(false);
      return;
    }

    if (!window.isSecureContext) {
      setVoiceError("Mic requires http://localhost:5173 (not 127.0.0.1 or LAN IP).");
      return;
    }

    const win = window as unknown as {
      SpeechRecognition?: new () => SpeechRecognitionLike;
      webkitSpeechRecognition?: new () => SpeechRecognitionLike;
    };
    const RecognitionCtor = win.SpeechRecognition || win.webkitSpeechRecognition;
    if (!RecognitionCtor) {
      setVoiceError("Voice input is supported in Chrome or Edge only.");
      return;
    }

    // Explicitly trigger browser mic permission prompt first
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      stream.getTracks().forEach((t) => t.stop());
    } catch {
      setVoiceError("Microphone permission denied. Allow mic access in the browser address bar.");
      return;
    }

    const recognition = new RecognitionCtor();
    recognition.lang = "en-IN";
    recognition.continuous = false;
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    baseInputRef.current = input.trim();

    recognition.onresult = (event) => {
      const transcript = Array.from(event.results)
        .map((res) => res[0]?.transcript ?? "")
        .join(" ")
        .trim();
      if (transcript) {
        setInput(baseInputRef.current ? `${baseInputRef.current} ${transcript}` : transcript);
      }
    };

    recognition.onerror = (event) => {
      const messages: Record<string, string> = {
        "not-allowed": "Mic blocked — click the lock icon in the address bar and allow Microphone.",
        "audio-capture": "No microphone detected on this device.",
        "no-speech": "Didn't hear anything — click the mic and speak clearly.",
        network: "Speech service network error (use Chrome/Edge with internet access).",
      };
      setVoiceError(messages[event.error] ?? `Voice error: ${event.error}`);
      setIsListening(false);
    };

    recognition.onend = () => {
      setIsListening(false);
    };

    recognitionRef.current = recognition;
    try {
      setIsListening(true);
      recognition.start();
    } catch (err) {
      setIsListening(false);
      setVoiceError(err instanceof Error ? err.message : "Could not start voice recognition.");
    }
  };

  return (
    <div className="flex flex-col h-full bg-white rounded-2xl border border-slate-200/80 shadow-sm overflow-hidden">
      {/* Chat Header */}
      <div className="px-5 py-3.5 border-b border-slate-100 flex items-center justify-between bg-gradient-to-r from-orange-50/70 to-white">
        <div className="flex items-center gap-2.5">
          <div className="mx-auto w-fit">
              <TwiggyLogo className="w-16 h-16 drop-shadow-md" />
            </div>
          <div>
            <h2 className="text-sm font-bold text-slate-900">Twiggy Genie Chat</h2>
            <p className="text-xs text-slate-500">
              English & Hinglish · Streaming MCP Tools
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {isSpeaking && (
            <button
              type="button"
              onClick={onStopSpeaking}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold bg-rose-50 text-rose-700 border border-rose-200 hover:bg-rose-100 transition animate-pulse"
            >
              <Square className="w-3 h-3 fill-rose-600" />
              Stop
            </button>
          )}
          <button
            type="button"
            onClick={onToggleVoiceReply}
            title={voiceReplyEnabled ? "Disable spoken replies" : "Speak Genie's replies"}
            className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-semibold border transition ${
              voiceReplyEnabled
                ? "bg-orange-50 text-orange-700 border-orange-200"
                : "bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100"
            }`}
          >
            {voiceReplyEnabled ? (
              <>
                <Volume2 className="w-3.5 h-3.5" />
                Voice On
              </>
            ) : (
              <>
                <VolumeX className="w-3.5 h-3.5" />
                Voice Off
              </>
            )}
          </button>
        </div>
      </div>

      {/* Messages Area */}
      <div className="flex-1 overflow-y-auto p-5 space-y-4 scrollbar-thin">
        {messages.length === 0 ? (
          <div className="max-w-xl mx-auto py-8 text-center space-y-5">
            <div className="w-14 h-14 mx-auto rounded-2xl bg-orange-100 text-orange-600 flex items-center justify-center">
              <Bot className="w-7 h-7" />
            </div>
            <div>
              <h3 className="text-xl font-extrabold text-slate-900">
                {greeting}, {user.name.split(" ")[0]}!
              </h3>
              <p className="text-sm text-slate-600 mt-1">{suggestion}</p>
            </div>

            {latestOrder && (
              <div className="flex justify-center">
                <button
                  type="button"
                  onClick={() =>
                    onSendMessage(
                      `Order my usual from ${latestOrder.restaurant_name || latestOrder.restaurant_id}`
                    )
                  }
                  className="inline-flex items-center gap-2 px-4 py-2 rounded-full bg-orange-500 hover:bg-orange-600 text-white text-xs font-semibold shadow-sm transition"
                >
                  <History className="w-3.5 h-3.5" />
                  Order your usual from {latestOrder.restaurant_name || latestOrder.restaurant_id}?
                </button>
              </div>
            )}

            <div className="flex flex-wrap justify-center gap-2 pt-2">
              {samplePrompts.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => onSendMessage(prompt)}
                  className="text-left px-3.5 py-2 rounded-xl bg-stone-50 hover:bg-orange-50 border border-slate-200 hover:border-orange-200 text-xs font-medium text-slate-700 hover:text-orange-800 transition"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => {
            if (msg.role === "system") {
              return (
                <div key={msg.id} className="flex justify-center">
                  <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-semibold">
                    <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
                    {msg.content}
                  </div>
                </div>
              );
            }

            const isUser = msg.role === "user";
            return (
              <div
                key={msg.id}
                className={`flex ${isUser ? "justify-end" : "justify-start"}`}
              >
                <div
                  className={`max-w-[85%] space-y-2 ${
                    isUser
                      ? "bg-orange-500 text-white rounded-2xl rounded-tr-sm px-4 py-2.5 shadow-xs"
                      : "bg-stone-50 text-slate-800 rounded-2xl rounded-tl-sm px-4 py-3 border border-slate-200/80"
                  }`}
                >
                  {!isUser && msg.toolTraces && msg.toolTraces.length > 0 && (
                    <div className="space-y-1.5 mb-2">
                      {msg.toolTraces.map((trace) => (
                        <ToolTraceCard key={trace.id} trace={trace} />
                      ))}
                    </div>
                  )}

                  <div
                  className={`max-w-[85%] space-y-2.5 ${
                    isUser
                      ? "bg-gradient-to-br from-orange-500 to-rose-500 text-white rounded-2xl rounded-tr-sm px-4 py-2.5 shadow-sm"
                      : "bg-gradient-to-b from-white to-orange-50/40 text-slate-800 rounded-2xl rounded-tl-sm px-4 py-3.5 border border-orange-100 shadow-xs"
                  }`}
                >
                  {!isUser && msg.toolTraces && msg.toolTraces.length > 0 && (
                    <div className="space-y-1.5 mb-2">
                      {msg.toolTraces.map((trace) => (
                        <ToolTraceCard key={trace.id} trace={trace} />
                      ))}
                    </div>
                  )}

                  {isUser ? (
                    <div className="text-sm leading-relaxed whitespace-pre-wrap">
                      {msg.content}
                    </div>
                  ) : (
                    <div>
                      {msg.content ? (
                        <FormattedMessage content={msg.content} />
                      ) : msg.isStreaming ? (
                        <span className="text-sm text-slate-400">Thinking...</span>
                      ) : null}
                      {msg.isStreaming && (
                        <span className="inline-block w-1.5 h-4 ml-1 bg-orange-500 animate-pulse align-middle rounded-xs" />
                      )}
                    </div>
                  )}
                </div>
                </div>
              </div>
            );
          })
        )}
        <div ref={endRef} />
      </div>
        {(isListening || voiceError) && (
        <div
          className={`px-4 py-1.5 text-xs font-medium border-t ${
            voiceError
              ? "bg-rose-50 text-rose-700 border-rose-200"
              : "bg-orange-50 text-orange-700 border-orange-200"
          }`}
        >
          {voiceError ?? "Listening... speak your order now"}
        </div>
      )}
      {/* Input Composer */}
      <form
        onSubmit={handleSubmit}
        className="p-3.5 border-t border-slate-100 bg-stone-50/70 flex items-center gap-2"
      >
        <button
          type="button"
          onClick={toggleVoiceInput}
          title={isListening ? "Stop listening" : "Speak your order"}
          className={`p-2.5 rounded-xl border transition shrink-0 ${
            isListening
              ? "bg-rose-500 text-white border-rose-500 animate-pulse"
              : "bg-white text-slate-600 border-slate-200 hover:bg-slate-100"
          }`}
        >
          {isListening ? <MicOff className="w-4 h-4" /> : <Mic className="w-4 h-4" />}
        </button>

        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={isStreaming}
          placeholder="Ask Genie in English or Hinglish... (e.g., 'spicy veg biryani under 350')"
          className="flex-1 bg-white px-4 py-2.5 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-400 text-sm disabled:opacity-60"
        />

        <button
          type="submit"
          disabled={isStreaming || !input.trim()}
          className="inline-flex items-center gap-1.5 px-4 py-2.5 rounded-xl bg-orange-500 hover:bg-orange-600 text-white text-sm font-semibold shadow-xs transition disabled:opacity-50"
        >
          <Send className="w-4 h-4" />
          Send
        </button>
      </form>
    </div>
  );
};
