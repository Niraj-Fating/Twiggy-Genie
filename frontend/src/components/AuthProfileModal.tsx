"use client";

import { useEffect, useState } from "react";
import { ShieldCheck, Sparkles, X, Zap } from "lucide-react";
import {
  ApiError,
  createDemoToken,
  getProfile,
  login,
  signup,
  updateProfile,
} from "@/lib/api";
import type { DietType, UserProfile } from "@/lib/types";

const CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Chennai",
  "Pune",
];

const DIETS: Array<{ value: DietType; label: string; desc: string }> = [
  { value: "veg", label: "Veg", desc: "Pure vegetarian" },
  { value: "jain", label: "Jain", desc: "Veg & Jain-friendly only" },
  { value: "eggetarian", label: "Eggetarian", desc: "Veg + egg" },
  { value: "nonveg", label: "Non-Veg", desc: "All dishes" },
];

const COMMON_ALLERGENS = [
  "peanuts",
  "dairy",
  "gluten",
  "shellfish",
  "soy",
  "egg",
  "tree_nuts",
];

const DEMO_PRESETS: Array<{
  label: string;
  subtitle: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget: number;
}> = [
  {
    label: "Veg · Bengaluru",
    subtitle: "₹500 · No peanuts",
    diet: "veg",
    allergens: ["peanuts"],
    city: "Bengaluru",
    budget: 500,
  },
  {
    label: "Jain · Mumbai",
    subtitle: "₹600 · No dairy",
    diet: "jain",
    allergens: ["dairy"],
    city: "Mumbai",
    budget: 600,
  },
  {
    label: "Non-Veg · Hyderabad",
    subtitle: "₹800 · No shellfish",
    diet: "nonveg",
    allergens: ["shellfish"],
    city: "Hyderabad",
    budget: 800,
  },
];

interface AuthProfileModalProps {
  open: boolean;
  token: string | null;
  profile: UserProfile | null;
  onClose: () => void;
  onAuthenticated: (token: string, profile: UserProfile) => void;
  onProfileUpdated: (profile: UserProfile) => void;
  onLogout: () => void;
}

export function AuthProfileModal({
  open,
  token,
  profile,
  onClose,
  onAuthenticated,
  onProfileUpdated,
  onLogout,
}: AuthProfileModalProps) {
  const [mode, setMode] = useState<"login" | "signup">(profile ? "login" : "signup");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [diet, setDiet] = useState<DietType>("veg");
  const [allergens, setAllergens] = useState<string[]>([]);
  const [customAllergen, setCustomAllergen] = useState("");
  const [city, setCity] = useState("Bengaluru");
  const [budget, setBudget] = useState("500");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (profile) {
      setName(profile.name || "");
      setDiet(profile.diet);
      setAllergens(profile.allergens || []);
      setCity(profile.city);
      setBudget(profile.budget ? String(profile.budget) : "");
    }
    setError(null);
  }, [profile, open]);

  if (!open) return null;

  const isEditing = Boolean(token && profile);

  function toggleAllergen(tag: string) {
    setAllergens((prev) =>
      prev.includes(tag) ? prev.filter((a) => a !== tag) : [...prev, tag]
    );
  }

  function addCustomAllergen() {
    const cleaned = customAllergen.trim().toLowerCase();
    if (!cleaned) return;
    if (!allergens.includes(cleaned)) {
      setAllergens((prev) => [...prev, cleaned]);
    }
    setCustomAllergen("");
  }

  async function handleDemoLogin(preset: (typeof DEMO_PRESETS)[number]) {
    setLoading(true);
    setError(null);
    try {
      const { token: demoToken } = await createDemoToken({
        diet: preset.diet,
        allergens: preset.allergens,
        city: preset.city,
        budget: preset.budget,
      });
      const demoProfile = await getProfile(demoToken);
      onAuthenticated(demoToken, demoProfile);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Demo login failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setLoading(true);
    setError(null);
    const parsedBudget = budget.trim() ? Number(budget) : null;
    if (parsedBudget !== null && (!Number.isFinite(parsedBudget) || parsedBudget <= 0)) {
      setError("Budget must be a positive number.");
      setLoading(false);
      return;
    }

    try {
      if (isEditing && token) {
        const updated = await updateProfile(token, {
          name,
          diet,
          allergens,
          city,
          budget: parsedBudget ? Math.round(parsedBudget) : null,
        });
        onProfileUpdated(updated);
        onClose();
      } else if (mode === "login") {
        const res = await login({ email, password });
        onAuthenticated(res.token, res.user);
        onClose();
      } else {
        const res = await signup({
          email,
          password,
          name,
          diet,
          allergens,
          city,
          budget: parsedBudget ? Math.round(parsedBudget) : null,
        });
        onAuthenticated(res.token, res.user);
        onClose();
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Request failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/45 p-4 backdrop-blur-xs">
      <div className="relative w-full max-w-lg rounded-2xl border border-[#e6e0d6] bg-white shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#e6e0d6] px-6 py-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-orange-600 text-white">
              <Sparkles className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-[#18181b]">
                {isEditing ? "Your Food Safety Profile" : "Welcome to Twiggy Genie"}
              </h2>
              <p className="text-xs text-[#64615b]">
                {isEditing
                  ? "Diet & allergen rules are enforced strictly in backend code."
                  : "Sign in or launch a quick isolated demo session."}
              </p>
            </div>
          </div>
          {isEditing && (
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg p-1.5 text-[#64615b] hover:bg-[#f4f1ec] hover:text-[#18181b]"
            >
              <X className="h-5 w-5" />
            </button>
          )}
        </div>

        <div className="soft-scroll max-h-[80vh] overflow-y-auto px-6 py-5">
          {!isEditing && (
            <div className="mb-5">
              <div className="mb-2 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#64615b]">
                <Zap className="h-3.5 w-3.5 text-orange-600" />
                Quick Demo Login
              </div>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                {DEMO_PRESETS.map((preset) => (
                  <button
                    key={preset.label}
                    type="button"
                    disabled={loading}
                    onClick={() => handleDemoLogin(preset)}
                    className="rounded-xl border border-orange-200 bg-orange-50/70 px-3 py-2.5 text-left transition hover:border-orange-400 hover:bg-orange-50 disabled:opacity-60"
                  >
                    <div className="text-xs font-bold text-orange-950">
                      {preset.label}
                    </div>
                    <div className="mt-0.5 text-[11px] text-orange-800/80">
                      {preset.subtitle}
                    </div>
                  </button>
                ))}
              </div>
            </div>
          )}

          {!isEditing && (
            <div className="mb-4 flex rounded-xl bg-[#f4f1ec] p-1">
              <button
                type="button"
                onClick={() => {
                  setMode("signup");
                  setError(null);
                }}
                className={`flex-1 rounded-lg py-1.5 text-xs font-semibold transition ${
                  mode === "signup"
                    ? "bg-white text-[#18181b] shadow-xs"
                    : "text-[#64615b]"
                }`}
              >
                Create Account
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("login");
                  setError(null);
                }}
                className={`flex-1 rounded-lg py-1.5 text-xs font-semibold transition ${
                  mode === "login"
                    ? "bg-white text-[#18181b] shadow-xs"
                    : "text-[#64615b]"
                }`}
              >
                Log In
              </button>
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-4">
            {!isEditing && (
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label className="mb-1 block text-xs font-semibold text-[#18181b]">
                    Email
                  </label>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full rounded-xl border border-[#e6e0d6] bg-[#faf8f5] px-3 py-2 text-sm outline-none focus:border-orange-500 focus:bg-white"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-semibold text-[#18181b]">
                    Password
                  </label>
                  <input
                    type="password"
                    required
                    minLength={6}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Min 6 characters"
                    className="w-full rounded-xl border border-[#e6e0d6] bg-[#faf8f5] px-3 py-2 text-sm outline-none focus:border-orange-500 focus:bg-white"
                  />
                </div>
              </div>
            )}

            {(isEditing || mode === "signup") && (
              <>
                <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-[#18181b]">
                      Name
                    </label>
                    <input
                      type="text"
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                      placeholder="Optional"
                      className="w-full rounded-xl border border-[#e6e0d6] bg-[#faf8f5] px-3 py-2 text-sm outline-none focus:border-orange-500 focus:bg-white"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-[#18181b]">
                      City
                    </label>
                    <select
                      value={city}
                      onChange={(e) => setCity(e.target.value)}
                      className="w-full rounded-xl border border-[#e6e0d6] bg-[#faf8f5] px-3 py-2 text-sm outline-none focus:border-orange-500 focus:bg-white"
                    >
                      {CITIES.map((c) => (
                        <option key={c} value={c}>
                          {c}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-semibold text-[#18181b]">
                      Budget (₹)
                    </label>
                    <input
                      type="number"
                      min={1}
                      value={budget}
                      onChange={(e) => setBudget(e.target.value)}
                      placeholder="500"
                      className="w-full rounded-xl border border-[#e6e0d6] bg-[#faf8f5] px-3 py-2 text-sm outline-none focus:border-orange-500 focus:bg-white"
                    />
                  </div>
                </div>

                <div>
                  <label className="mb-1.5 block text-xs font-semibold text-[#18181b]">
                    Diet Gate
                  </label>
                  <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {DIETS.map((d) => (
                      <button
                        key={d.value}
                        type="button"
                        onClick={() => setDiet(d.value)}
                        className={`rounded-xl border px-3 py-2 text-left transition ${
                          diet === d.value
                            ? "border-emerald-600 bg-emerald-50 text-emerald-950"
                            : "border-[#e6e0d6] bg-[#faf8f5] text-[#64615b] hover:border-stone-400"
                        }`}
                      >
                        <div className="text-xs font-bold">{d.label}</div>
                        <div className="text-[10px] opacity-80">{d.desc}</div>
                      </button>
                    ))}
                  </div>
                </div>

                <div>
                  <label className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-[#18181b]">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                    Allergen Blocklist (synonyms like groundnut/paneer/wheat auto-normalize)
                  </label>
                  <div className="flex flex-wrap gap-1.5">
                    {COMMON_ALLERGENS.map((tag) => {
                      const active = allergens.includes(tag);
                      return (
                        <button
                          key={tag}
                          type="button"
                          onClick={() => toggleAllergen(tag)}
                          className={`rounded-full border px-3 py-1 text-xs font-medium capitalize transition ${
                            active
                              ? "border-red-500 bg-red-50 text-red-800"
                              : "border-[#e6e0d6] bg-white text-[#64615b] hover:border-stone-400"
                          }`}
                        >
                          {active ? `× ${tag.replace("_", " ")}` : `+ ${tag.replace("_", " ")}`}
                        </button>
                      );
                    })}
                  </div>
                  <div className="mt-2 flex gap-2">
                    <input
                      type="text"
                      value={customAllergen}
                      onChange={(e) => setCustomAllergen(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          addCustomAllergen();
                        }
                      }}
                      placeholder="Add allergen (e.g. groundnut, paneer, wheat)"
                      className="flex-1 rounded-xl border border-[#e6e0d6] bg-[#faf8f5] px-3 py-1.5 text-xs outline-none focus:border-orange-500 focus:bg-white"
                    />
                    <button
                      type="button"
                      onClick={addCustomAllergen}
                      className="rounded-xl border border-[#e6e0d6] bg-white px-3 py-1.5 text-xs font-semibold text-[#18181b] hover:bg-[#f4f1ec]"
                    >
                      Add
                    </button>
                  </div>
                </div>
              </>
            )}

            {error && (
              <div className="rounded-xl border border-red-200 bg-red-50 px-3 py-2 text-xs font-medium text-red-700">
                {error}
              </div>
            )}

            <div className="flex items-center justify-between gap-3 pt-1">
              {isEditing ? (
                <button
                  type="button"
                  onClick={() => {
                    onLogout();
                    onClose();
                  }}
                  className="text-xs font-semibold text-red-600 hover:underline"
                >
                  Sign Out
                </button>
              ) : (
                <span className="text-[11px] text-[#64615b]">
                  Isolated per-user carts & orders
                </span>
              )}
              <button
                type="submit"
                disabled={loading}
                className="rounded-xl bg-orange-600 px-5 py-2.5 text-sm font-bold text-white shadow-sm transition hover:bg-orange-700 disabled:opacity-60"
              >
                {loading
                  ? "Saving..."
                  : isEditing
                    ? "Save Profile"
                    : mode === "login"
                      ? "Log In"
                      : "Create & Start Ordering"}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
