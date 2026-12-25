"use client";

import { useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  Mic,
  MicOff,
  Send,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
} from "lucide-react";
import { stripRestaurantDataTags } from "@/lib/api";
import {
  type BrowserSpeechRecognition,
  getSpeechRecognitionCtor,
  speakText,
  stopSpeaking,
} from "@/lib/speech";
import type { ChatMessage, QuickChip, WeatherInfo } from "@/lib/types";
import { ToolCallTraceCard } from "./ToolCallTrace";

interface ChatPanelProps {
  messages: ChatMessage[];
  quickChips: QuickChip[];
  weather: WeatherInfo | null;
  sending: boolean;
  onSend: (text: string) => void;
  onStop: () => void;
}

function renderInline(line: string): React.ReactNode[] {
  const parts: React.ReactNode[] = [];
  const tokenRe = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRe.exec(line)) !== null) {
    if (match.index > lastIndex) {
      parts.push(line.slice(lastIndex, match.index));
    }
    const token = match[0];
    if (token.startsWith("**") && token.endsWith("**")) {
      parts.push(
        <strong key={match.index} className="font-bold text-[#18181b]">
          {token.slice(2, -2)}
        </strong>
      );
    } else if (token.startsWith("`") && token.endsWith("`")) {
      parts.push(
        <code
          key={match.index}
          className="font-mono-code rounded bg-[#f4f1ec] px-1 py-0.5 text-[11px] text-orange-900"
        >
          {token.slice(1, -1)}
        </code>
      );
    }
    lastIndex = match.index + token.length;
  }

  if (lastIndex < line.length) {
    parts.push(line.slice(lastIndex));
  }
  return parts;
}

function FormattedText({ text }: { text: string }) {
  const clean = stripRestaurantDataTags(text);
  const lines = clean.split("\n");
  return (
    <div className="space-y-1.5 text-sm leading-relaxed">
      {lines.map((line, idx) => {
        const trimmed = line.trim();
        if (!trimmed) return <div key={idx} className="h-1" />;
        if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-orange-500" />
              <span>{renderInline(trimmed.slice(2))}</span>
            </div>
          );
        }
        return <p key={idx}>{renderInline(line)}</p>;
      })}
    </div>
  );
}

export function ChatPanel({
  messages,
  quickChips,
  weather,
  sending,
  onSend,
  onStop,
}: ChatPanelProps) {
  const [input, setInput] = useState("");
  const [listening, setListening] = useState(false);
  const [voiceReply, setVoiceReply] = useState(false);
  const [speechSupported, setSpeechSupported] = useState(false);
  const [speechError, setSpeechError] = useState<string | null>(null);
  const recognitionRef = useRef<BrowserSpeechRecognition | null>(null);
  const lastSpokenIdRef = useRef<string | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setSpeechSupported(Boolean(getSpeechRecognitionCtor()));
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    if (!voiceReply) {
      stopSpeaking();
      return;
    }
    const last = messages[messages.length - 1];
    if (
      last &&
      last.role === "assistant" &&
      !last.streaming &&
      last.content &&
      last.id !== lastSpokenIdRef.current
    ) {
      lastSpokenIdRef.current = last.id;
      speakText(last.content);
    }
  }, [messages, voiceReply]);

  function toggleVoiceInput() {
    setSpeechError(null);
    if (listening && recognitionRef.current) {
      recognitionRef.current.stop();
      setListening(false);
      return;
    }
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) {
      setSpeechError("Web Speech API is not supported in this browser.");
      return;
    }
    const recognition = new Ctor();
    recognition.lang = "en-IN";
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    recognition.onresult = (event) => {
      const transcript = event.results[0]?.[0]?.transcript?.trim();
      if (transcript) {
        setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
      }
    };
    recognition.onerror = (event) => {
      setSpeechError(`Voice input error: ${event.error}`);
      setListening(false);
    };
    recognition.onend = () => {
      setListening(false);
    };
    recognitionRef.current = recognition;
    setListening(true);
    recognition.start();
  }

  function submit() {
    const trimmed = input.trim();
    if (!trimmed || sending) return;
    setInput("");
    onSend(trimmed);
  }

  return (
    <section className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-2xl border border-[#e6e0d6] bg-white shadow-xs">
      {/* Quick-order chips powered by Open-Meteo + time of day */}
      <div className="border-b border-[#e6e0d6] bg-[#faf8f5] px-4 py-2.5">
        <div className="mb-1.5 flex items-center justify-between gap-2 text-[11px] text-[#64615b]">
          <span className="font-semibold uppercase tracking-wider">
            Quick Cravings
          </span>
          {weather && (
            <span className="flex items-center gap-1 rounded-full bg-white px-2 py-0.5 text-[10px] font-semibold text-[#18181b] shadow-2xs">
              <span>{weather.emoji}</span>
              <span>
                {weather.temperatureC}°C · {weather.condition}
              </span>
              {weather.source === "open-meteo" && (
                <span className="text-[#64615b]">· Open-Meteo</span>
              )}
            </span>
          )}
        </div>
        <div className="flex flex-wrap gap-1.5">
          {quickChips.map((chip) => (
            <button
              key={chip.id}
              type="button"
              disabled={sending}
              onClick={() => onSend(chip.prompt)}
              className="group flex items-center gap-1.5 rounded-full border border-[#e6e0d6] bg-white px-3 py-1 text-xs font-medium text-[#18181b] transition hover:border-orange-400 hover:bg-orange-50 disabled:opacity-50"
            >
              <span>{chip.label}</span>
              <span className="rounded-full bg-[#f4f1ec] px-1.5 py-0.5 text-[9px] font-bold text-[#64615b] group-hover:bg-orange-100 group-hover:text-orange-800">
                {chip.tag}
              </span>
            </button>
          ))}
        </div>
      </div>

      {/* Message list */}
      <div className="soft-scroll flex-1 space-y-4 overflow-y-auto p-4 sm:p-5">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center py-10 text-center">
            <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-orange-100 text-orange-600">
              <Sparkles className="h-6 w-6" />
            </div>
            <h3 className="text-base font-bold text-[#18181b]">
              Kya khane ka mood hai?
            </h3>
            <p className="mt-1 max-w-md text-xs leading-relaxed text-[#64615b]">
              Order in English, Hinglish, or by voice. Genie searches via Remote MCP,
              enforces your diet & allergen rules in backend code, shows a tool trace,
              and always waits for your explicit <strong>yes</strong> before ordering.
            </p>
          </div>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}
            >
              <div
                className={`max-w-[88%] space-y-2 ${
                  msg.role === "user"
                    ? "rounded-2xl rounded-br-sm bg-[#18181b] px-4 py-2.5 text-white"
                    : "w-full max-w-[92%]"
                }`}
              >
                {msg.role === "assistant" && msg.toolCalls && msg.toolCalls.length > 0 && (
                  <div className="space-y-1.5">
                    {msg.toolCalls.map((trace) => (
                      <ToolCallTraceCard key={trace.id} trace={trace} />
                    ))}
                  </div>
                )}

                {msg.role === "user" ? (
                  <p className="text-sm leading-relaxed">{msg.content}</p>
                ) : msg.error ? (
                  <div className="flex items-start gap-2 rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-800">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />
                    <span>{msg.error}</span>
                  </div>
                ) : msg.content ? (
                  <div className="rounded-2xl rounded-bl-sm border border-[#e6e0d6] bg-[#faf8f5] px-4 py-3 text-[#18181b]">
                    <FormattedText text={msg.content} />
                  </div>
                ) : msg.streaming ? (
                  <div className="inline-flex items-center gap-2 rounded-2xl border border-[#e6e0d6] bg-[#faf8f5] px-4 py-2.5 text-xs font-medium text-[#64615b]">
                    <span className="h-2 w-2 animate-pulse rounded-full bg-orange-500" />
                    Thinking with MCP tools…
                  </div>
                ) : null}
              </div>
            </div>
          ))
        )}
        <div ref={endRef} />
      </div>

      {/* Composer */}
      <div className="border-t border-[#e6e0d6] bg-[#faf8f5] p-3">
        {speechError && (
          <div className="mb-2 rounded-lg bg-red-50 px-2.5 py-1 text-[11px] font-medium text-red-700">
            {speechError}
          </div>
        )}
        <div className="flex items-end gap-2">
          <button
            type="button"
            onClick={toggleVoiceInput}
            title={
              speechSupported
                ? listening
                  ? "Stop voice input"
                  : "Speak in English or Hinglish (en-IN)"
                : "SpeechRecognition unavailable in this browser"
            }
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition ${
              listening
                ? "animate-pulse border-red-500 bg-red-600 text-white"
                : "border-[#e6e0d6] bg-white text-[#18181b] hover:border-orange-400 hover:text-orange-600"
            }`}
          >
            {listening ? <MicOff className="h-4 w-4" /> : <Mic className="h-4 w-4" />}
          </button>

          <button
            type="button"
            onClick={() => setVoiceReply((prev) => !prev)}
            title={voiceReply ? "Mute voice replies" : "Read Genie replies aloud"}
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition ${
              voiceReply
                ? "border-orange-500 bg-orange-50 text-orange-700"
                : "border-[#e6e0d6] bg-white text-[#64615b] hover:border-stone-400 hover:text-[#18181b]"
            }`}
          >
            {voiceReply ? (
              <Volume2 className="h-4 w-4" />
            ) : (
              <VolumeX className="h-4 w-4" />
            )}
          </button>

          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit();
              }
            }}
            placeholder='Try: "spicy veg under ₹300, no peanuts" or "make it two" or "haan kar do"'
            className="max-h-28 min-h-10 flex-1 resize-none rounded-xl border border-[#e6e0d6] bg-white px-3.5 py-2.5 text-sm outline-none focus:border-orange-500"
          />

          {sending ? (
            <button
              type="button"
              onClick={onStop}
              className="flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-[#18181b] px-4 text-xs font-bold text-white transition hover:bg-stone-800"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Stop
            </button>
          ) : (
            <button
              type="button"
              disabled={!input.trim()}
              onClick={submit}
              className="flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-orange-600 px-4 text-xs font-bold text-white transition hover:bg-orange-700 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              Send
            </button>
          )}
        </div>
      </div>
    </section>
  );
}
