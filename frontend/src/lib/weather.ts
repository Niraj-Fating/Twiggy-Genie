import type { QuickChip, WeatherInfo } from "./types";

function describeWmoCode(code: number, precipMm: number): { condition: string; emoji: string } {
  if (precipMm > 0 || [51, 53, 55, 61, 63, 65, 80, 81, 82, 95, 96, 99].includes(code)) {
    return { condition: "Rainy", emoji: "🌧️" };
  }
  if ([71, 73, 75, 77, 85, 86].includes(code)) {
    return { condition: "Chilly", emoji: "❄️" };
  }
  if ([45, 48].includes(code)) {
    return { condition: "Misty", emoji: "🌫️" };
  }
  if ([1, 2, 3].includes(code)) {
    return { condition: "Cloudy", emoji: "⛅" };
  }
  return { condition: "Clear", emoji: "☀️" };
}

export async function fetchOpenMeteoWeather(
  lat: number,
  lng: number,
  signal?: AbortSignal
): Promise<WeatherInfo> {
  try {
    const url =
      `https://api.open-meteo.com/v1/forecast?latitude=${encodeURIComponent(lat)}` +
      `&longitude=${encodeURIComponent(lng)}&current=temperature_2m,precipitation,weather_code`;
    const resp = await fetch(url, { signal });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = (await resp.json()) as {
      current?: {
        temperature_2m?: number;
        precipitation?: number;
        weather_code?: number;
      };
    };
    const temp = Number(data.current?.temperature_2m ?? 28);
    const precip = Number(data.current?.precipitation ?? 0);
    const code = Number(data.current?.weather_code ?? 0);
    const { condition, emoji } = describeWmoCode(code, precip);
    return {
      temperatureC: Math.round(temp),
      precipitationMm: precip,
      weatherCode: code,
      condition,
      emoji,
      source: "open-meteo",
    };
  } catch {
    return {
      temperatureC: 28,
      precipitationMm: 0,
      weatherCode: 0,
      condition: "Pleasant",
      emoji: "🌤️",
      source: "fallback",
    };
  }
}

export function buildQuickOrderChips(
  city: string,
  weather: WeatherInfo | null,
  hour: number = new Date().getHours()
): QuickChip[] {
  const chips: QuickChip[] = [];

  if (weather && weather.condition === "Rainy") {
    chips.push({
      id: "rainy",
      label: "Rainy craving · Hot street food",
      prompt: `Baarish ho rahi hai in ${city}! Show me hot street food or spicy comfort dishes under ₹350.`,
      tag: `${weather.emoji} ${weather.temperatureC}°C`,
    });
  } else if (weather && weather.temperatureC >= 32) {
    chips.push({
      id: "warm",
      label: "Warm day · Light & fresh",
      prompt: `It's ${weather.temperatureC}°C in ${city}. Suggest something light, healthy, or cooling under ₹350.`,
      tag: `${weather.emoji} ${weather.temperatureC}°C`,
    });
  } else if (weather && weather.temperatureC <= 20) {
    chips.push({
      id: "cool",
      label: "Chilly · Warm comfort bowl",
      prompt: `It's cool (${weather.temperatureC}°C) in ${city}. Find warm North Indian or Biryani options under ₹400.`,
      tag: `${weather.emoji} ${weather.temperatureC}°C`,
    });
  }

  if (hour >= 6 && hour < 11) {
    chips.push({
      id: "morning",
      label: "Breakfast · South Indian",
      prompt: `Morning breakfast in ${city}: find fast South Indian dishes arriving in under 35 minutes.`,
      tag: "Morning",
    });
  } else if (hour >= 11 && hour < 16) {
    chips.push({
      id: "lunch",
      label: "Quick lunch under ₹300",
      prompt: `Quick lunch in ${city} under ₹300 with rating above 4.0.`,
      tag: "Lunch",
    });
  } else if (hour >= 16 && hour < 19) {
    chips.push({
      id: "evening",
      label: "Evening snack / Chaat",
      prompt: `Sham ke liye kuch chatpata Street Food in ${city} under ₹250.`,
      tag: "Evening",
    });
  } else if (hour >= 19 && hour < 23) {
    chips.push({
      id: "dinner",
      label: "Dinner · Spicy biryani",
      prompt: `Dinner ke liye spicy biryani or North Indian in ${city} under ₹400.`,
      tag: "Dinner",
    });
  } else {
    chips.push({
      id: "latenight",
      label: "Late-night cravings",
      prompt: `Late night bhookh in ${city} — show open restaurants with desserts or biryani.`,
      tag: "Late night",
    });
  }

  chips.push({
    id: "usual",
    label: "Order my usual?",
    prompt: "Check my past orders — kya mera usual order kar dein?",
    tag: "Memory",
  });

  chips.push({
    id: "safe_top",
    label: "Top-rated safe pick",
    prompt: `Find the highest-rated open restaurant in ${city} that matches my diet and allergies.`,
    tag: "Safe",
  });

  return chips.slice(0, 4);
}
