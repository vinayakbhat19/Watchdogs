"""Recognize provider-specific API key formats without sending credentials anywhere."""
CLOUD_PROVIDERS = {
    "openai": {"name":"OpenAI","url":"https://api.openai.com/v1"},
    "gemini": {"name":"Google Gemini","url":"https://generativelanguage.googleapis.com/v1beta/openai"},
    "huggingface": {"name":"Hugging Face","url":"https://router.huggingface.co/v1"},
    "openrouter": {"name":"OpenRouter","url":"https://openrouter.ai/api/v1"},
    "groq": {"name":"Groq","url":"https://api.groq.com/openai/v1"},
    "deepseek": {"name":"DeepSeek","url":"https://api.deepseek.com"},
}
def detect_provider(key: str):
    for prefix, provider in (
        ("sk-or-v1-","openrouter"), ("gsk_","groq"), ("hf_","huggingface"),
        ("AIza","gemini"), ("sk-proj-","openai"), ("sk-svcacct-","openai"),
    ):
        if key.startswith(prefix): return provider
    return None
