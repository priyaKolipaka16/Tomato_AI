import os
from app.config import USD_INR_RATE

PRICES = {
    "groq": (float(os.getenv("GROQ_INPUT_USD_PER_MILLION", "0.33")),
             float(os.getenv("GROQ_OUTPUT_USD_PER_MILLION", "0.71"))),
    "gemini": (float(os.getenv("GEMINI_INPUT_USD_PER_MILLION", "0.75")),
               float(os.getenv("GEMINI_OUTPUT_USD_PER_MILLION", "3.75"))),
}


def calculate_cost_inr(provider: str, prompt_tokens: int, completion_tokens: int) -> float:
    input_rate, output_rate = PRICES[provider]
    usd = (max(0, prompt_tokens) * input_rate + max(0, completion_tokens) * output_rate) / 1_000_000
    return round(usd * USD_INR_RATE, 8)


def estimate_cost_inr(prompt_tokens: int, max_tokens: int) -> float:
    estimates = [calculate_cost_inr(name, prompt_tokens, max_tokens) for name in PRICES]
    return max(estimates) if estimates else 0.0
