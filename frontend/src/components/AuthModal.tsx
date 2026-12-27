import React, { useState } from "react";
import { ShieldCheck, Sparkles, UtensilsCrossed, Zap } from "lucide-react";
import { createDemoToken, getMe, login, signup } from "../lib/api";
import {
  COMMON_ALLERGENS,
  SUPPORTED_CITIES,
  type DietType,
  type UserProfile,
} from "../types";

interface AuthModalProps {
  onAuthenticated: (token: string, user: UserProfile) => void;
}

const DEMO_PROFILES: {
  label: string;
  subtitle: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
  badgeColor: string;
}[] = [
  {
    label: "Veg + Peanut Allergy",
    subtitle: "Bengaluru · Budget ₹500",
    diet: "veg",
    allergens: ["peanut"],
    city: "Bengaluru",
    budget: 500,
    badgeColor: "bg-emerald-100 text-emerald-800 border-emerald-200",
  },
  {
    label: "Strict Jain Profile",
    subtitle: "Mumbai · Budget ₹600",
    diet: "jain",
    allergens: [],
    city: "Mumbai",
    budget: 600,
    badgeColor: "bg-amber-100 text-amber-800 border-amber-200",
  },
  {
    label: "Non-Veg + Shellfish Allergy",
    subtitle: "Chennai · Budget ₹700",
    diet: "nonveg",
    allergens: ["shellfish"],
    city: "Chennai",
    budget: 700,
    badgeColor: "bg-rose-100 text-rose-800 border-rose-200",
  },
];

export const AuthModal: React.FC<AuthModalProps> = ({ onAuthenticated }) => {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [city, setCity] = useState<string>("Bengaluru");
  const [address, setAddress] = useState("100 Feet Road, Indiranagar, Bengaluru");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [budget, setBudget] = useState(500);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggleAllergen = (item: string) => {
    setAllergens((prev) =>
      prev.includes(item) ? prev.filter((a) => a !== item) : [...prev, item]
    );
  };

  const handleDemoLogin = async (preset: (typeof DEMO_PROFILES)[number]) => {
    setError(null);
    setLoading(true);
    try {
      const { token } = await createDemoToken({
        diet: preset.diet,
        allergens: preset.allergens,
        city: preset.city,
        budget: preset.budget,
      });
      const user = await getMe(token);
      onAuthenticated(token, user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Demo login failed");
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      if (mode === "login") {
        const res = await login(email.trim(), password);
        onAuthenticated(res.token, res.user);
      } else {
        const res = await signup({
          email: email.trim(),
          password,
          name: name.trim() || "Twiggy Foodie",
          city,
          address: address.trim(),
          diet,
          allergens,
          default_budget: budget,
        });
        onAuthenticated(res.token, res.user);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-orange-50 via-stone-50 to-amber-50 flex items-center justify-center p-4">
      <div className="w-full max-w-4xl grid md:grid-cols-5 bg-white rounded-3xl shadow-xl border border-orange-100 overflow-hidden">
        {/* Left Hero & Quick Demo Profiles */}
        <div className="md:col-span-2 bg-gradient-to-b from-orange-500 to-orange-600 text-white p-7 flex flex-col justify-between">
          <div>
            <div className="inline-flex items-center gap-2 bg-white/15 backdrop-blur px-3 py-1.5 rounded-full text-xs font-semibold tracking-wide mb-5">
              <Sparkles className="w-3.5 h-3.5" />
              Powered by Gemini + MCP
            </div>
            <div className="flex items-center gap-2.5 mb-3">
              <div className="w-10 h-10 rounded-2xl bg-white text-orange-600 flex items-center justify-center shadow-sm">
                <UtensilsCrossed className="w-5 h-5" />
              </div>
              <h1 className="text-2xl font-extrabold tracking-tight">Twiggy Genie</h1>
            </div>
            <p className="text-orange-50/90 text-sm leading-relaxed mb-6">
              Conversational food ordering in English & Hinglish with code-enforced diet,
              allergen, and two-step order confirmation guardrails.
            </p>

            <div className="space-y-2.5">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-orange-100">
                <Zap className="w-3.5 h-3.5" />
                1-Click Quick Demo Profiles
              </div>
              {DEMO_PROFILES.map((preset) => (
                <button
                  key={preset.label}
                  type="button"
                  disabled={loading}
                  onClick={() => handleDemoLogin(preset)}
                  className="w-full text-left bg-white/10 hover:bg-white/20 active:scale-[0.99] transition rounded-xl p-3 border border-white/20 disabled:opacity-50"
                >
                  <div className="font-semibold text-sm text-white">{preset.label}</div>
                  <div className="text-xs text-orange-100 mt-0.5">{preset.subtitle}</div>
                </button>
              ))}
            </div>
          </div>

          <div className="mt-6 pt-4 border-t border-white/20 flex items-center gap-2 text-xs text-orange-100">
            <ShieldCheck className="w-4 h-4 shrink-0" />
            <span>Every demo profile creates an isolated user session.</span>
          </div>
        </div>

        {/* Right Auth Form */}
        <div className="md:col-span-3 p-7 flex flex-col justify-center">
          <div className="flex gap-1 bg-slate-100 p-1 rounded-xl mb-6 w-fit">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setError(null);
              }}
              className={`px-4 py-1.5 rounded-lg text-sm font-semibold transition ${
                mode === "login"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Log In
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("signup");
                setError(null);
              }}
              className={`px-4 py-1.5 rounded-lg text-sm font-semibold transition ${
                mode === "signup"
                  ? "bg-white text-slate-900 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              Sign Up
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {mode === "signup" && (
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Full Name
                </label>
                <input
                  type="text"
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="Aarav Sharma"
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-400 text-sm"
                />
              </div>
            )}

            <div className="grid sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Email
                </label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-400 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Password
                </label>
                <input
                  type="password"
                  required
                  minLength={6}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full px-3.5 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-400 text-sm"
                />
              </div>
            </div>

            {mode === "signup" && (
              <>
                <div className="grid sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      City
                    </label>
                    <select
                      value={city}
                      onChange={(e) => setCity(e.target.value)}
                      className="w-full px-3.5 py-2 rounded-xl border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-orange-400 text-sm"
                    >
                      {SUPPORTED_CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Diet Preference
                    </label>
                    <select
                      value={diet}
                      onChange={(e) => setDiet(e.target.value as DietType)}
                      className="w-full px-3.5 py-2 rounded-xl border border-slate-200 bg-white focus:outline-none focus:ring-2 focus:ring-orange-400 text-sm"
                    >
                      <option value="veg">Vegetarian</option>
                      <option value="jain">Jain</option>
                      <option value="eggetarian">Eggetarian</option>
                      <option value="nonveg">Non-Veg</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Delivery Address
                  </label>
                  <input
                    type="text"
                    value={address}
                    onChange={(e) => setAddress(e.target.value)}
                    placeholder="Flat 4B, MG Road"
                    className="w-full px-3.5 py-2 rounded-xl border border-slate-200 focus:outline-none focus:ring-2 focus:ring-orange-400 text-sm"
                  />
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                    Allergens (Strict Block)
                  </label>
                  <div className="flex flex-wrap gap-1.5">
                    {COMMON_ALLERGENS.map((item) => {
                      const active = allergens.includes(item);
                      return (
                        <button
                          key={item}
                          type="button"
                          onClick={() => toggleAllergen(item)}
                          className={`px-2.5 py-1 rounded-full text-xs font-medium border transition ${
                            active
                              ? "bg-rose-500 text-white border-rose-500"
                              : "bg-slate-50 text-slate-700 border-slate-200 hover:border-slate-300"
                          }`}
                        >
                          {item.replace("_", " ")}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div>
                  <label className="block text-xs font-semibold text-slate-700 mb-1">
                    Default Meal Budget (₹{budget})
                  </label>
                  <input
                    type="range"
                    min={200}
                    max={2500}
                    step={50}
                    value={budget}
                    onChange={(e) => setBudget(Number(e.target.value))}
                    className="w-full accent-orange-500"
                  />
                </div>
              </>
            )}

            {error && (
              <div className="text-xs text-rose-700 bg-rose-50 border border-rose-200 rounded-xl px-3 py-2">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              className="w-full bg-orange-500 hover:bg-orange-600 text-white font-semibold py-2.5 rounded-xl shadow-sm transition disabled:opacity-50"
            >
              {loading
                ? "Signing in..."
                : mode === "login"
                ? "Log In to Twiggy Genie"
                : "Create Account"}
            </button>
          </form>
        </div>
      </div>
    </div>
  );
};
