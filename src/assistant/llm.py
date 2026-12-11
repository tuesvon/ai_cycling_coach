"""LLM transport. No network activity at import; environment overrides .env."""
from dataclasses import dataclass, field, replace
import math
import os
from pathlib import Path
import re
from time import perf_counter
from urllib.parse import urlsplit

from dotenv import dotenv_values
import requests
from openai import OpenAI

DEFAULT_SYSTEM_PROMPT = (
    "Ты — профессиональный AI Cycling Coach. "
    "Помогаешь анализировать велосипедные тренировки "
    "и давать рекомендации спортсменам. "
    "Отвечай на русском языке. "
    "Опирайся на предоставленные данные. "
    "Не выдумывай показатели, события и результаты тренировок. "
    "Если данных недостаточно, прямо сообщи об этом. "
    "Отделяй факты от предположений и рекомендаций. "
    "Не ставь медицинские диагнозы."
)
ENV_PATH = Path(__file__).resolve().parents[2] / '.env'


class LLMError(RuntimeError):
    """Safe transport or generation error; no prompt or credentials in message."""


@dataclass(frozen=True)
class LLMConfig:
    provider: str = 'ollama'
    base_url: str = 'http://localhost:11434/v1'
    api_key: str = field(default='ollama', repr=False)
    model: str = 'gemma4:e4b'
    temperature: float = 0.7
    context_length: int = 32768
    timeout_seconds: float = 300
    thinking: bool = False
    max_output_tokens: int = 4096

    @property
    def ollama_root(self):
        url = self.base_url.rstrip('/')
        return url[:-3] if url.endswith('/v1') else url


@dataclass(frozen=True)
class LLMResult:
    text: str
    elapsed_seconds: float
    prompt_tokens: int | None = None
    generated_tokens: int | None = None
    cached_prompt_tokens: int | None = None
    prompt_seconds: float | None = None
    generation_seconds: float | None = None
    load_seconds: float | None = None
    finish_reason: str | None = None

    @property
    def generation_tokens_per_second(self):
        if self.generated_tokens is not None and self.generation_seconds:
            return self.generated_tokens / self.generation_seconds
        return None


def load_llm_config(environ=None, env_path=ENV_PATH):
    values = {**dotenv_values(env_path, interpolate=False),
              **(os.environ if environ is None else environ)}

    def get(name, default):
        value = values.get(name, default)
        if value is None or not str(value).strip():
            raise LLMError(f'Empty LLM setting: {name}')
        return str(value).strip()

    def numeric(name, default, cast, minimum, maximum):
        try:
            value = cast(get(name, default))
        except (ValueError, TypeError):
            raise LLMError(f'Invalid numeric LLM setting: {name}') from None
        if not math.isfinite(value) or not minimum <= value <= maximum:
            raise LLMError(f'Out-of-range LLM setting: {name}')
        return value

    provider = get('LLM_PROVIDER', 'ollama').lower()
    if provider not in {'ollama', 'openai_compatible'}:
        raise LLMError('Unsupported LLM_PROVIDER')
    url = get('LLM_BASE_URL', 'http://localhost:11434/v1' if provider == 'ollama' else '').rstrip('/')
    try:
        parsed = urlsplit(url)
        valid = (parsed.scheme in {'http', 'https'} and parsed.hostname
                 and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment)
        _ = parsed.port
    except ValueError:
        valid = False
    if not valid:
        raise LLMError('Invalid LLM_BASE_URL')
    key = get('LLM_API_KEY', 'ollama' if provider == 'ollama' else '')
    model = get('LLM_MODEL', 'gemma4:e4b' if provider == 'ollama' else '')
    thinking = get('LLM_THINKING', 'false').lower()
    if thinking not in {'true', 'false'}:
        raise LLMError('LLM_THINKING must be true or false')
    context = numeric('LLM_CONTEXT_LENGTH', 32768, int, 1024, 262144)
    output = numeric('LLM_MAX_OUTPUT_TOKENS', 4096, int, 1, 65536)
    if output >= context:
        raise LLMError('LLM_MAX_OUTPUT_TOKENS must be smaller than context')
    return LLMConfig(provider, url, key, model,
                     numeric('LLM_TEMPERATURE', 0.7, float, 0, 2), context,
                     numeric('LLM_TIMEOUT_SECONDS', 300, float, 1, 3600),
                     thinking == 'true', output)


def clean_answer(content):
    if not isinstance(content, str):
        raise LLMError('LLM returned no text')
    text = content.strip()
    # Only remove leading reasoning or a provider's orphan closing marker.
    if re.match(r'^<think\s*>', text, re.I):
        text, count = re.subn(r'^<think\s*>.*?</think\s*>\s*', '', text, count=1, flags=re.I | re.S)
        if not count:
            raise LLMError('Incomplete thinking block')
    elif re.search(r'</think\s*>', text, re.I) and not re.search(r'<think\s*>', text, re.I):
        text = re.split(r'</think\s*>', text, maxsplit=1, flags=re.I)[1].strip()
    if not text or re.search(r'</?think\s*>', text, re.I):
        raise LLMError('Empty answer or unexpected thinking markup')
    return text


def _seconds(data, key):
    value = data.get(key)
    return value / 1e9 if isinstance(value, (int, float)) and value >= 0 else None


def ollama_chat(config, messages, *, keep_alive=None, response_schema=None):
    payload = {'model': config.model, 'messages': messages, 'stream': False,
               'think': config.thinking, 'options': {'temperature': config.temperature,
               'num_ctx': config.context_length, 'num_predict': config.max_output_tokens}}
    if response_schema is not None:
        payload['format'] = response_schema
    if keep_alive is not None:
        payload['keep_alive'] = keep_alive
    headers = {'Authorization': f'Bearer {config.api_key}'}
    start = perf_counter()
    try:
        response = requests.post(config.ollama_root + '/api/chat', json=payload,
                                 headers=headers, timeout=(10, config.timeout_seconds), allow_redirects=False)
        if response.status_code != 200:
            raise LLMError(f'Ollama HTTP status {response.status_code}')
        data = response.json()
    except requests.RequestException as exc:
        raise LLMError(f'Ollama request failed ({type(exc).__name__})') from None
    except ValueError:
        raise LLMError('Ollama returned invalid JSON') from None
    if not isinstance(data, dict) or data.get('error') or data.get('done') is not True:
        raise LLMError('Ollama returned an incomplete or error response')
    reason = data.get('done_reason')
    if reason in {'length', 'max_tokens'}:
        raise LLMError('LLM output reached token limit; partial answer rejected')
    message = data.get('message')
    if not isinstance(message, dict):
        raise LLMError('Ollama returned no message')
    return LLMResult(clean_answer(message.get('content')), perf_counter()-start,
                     data.get('prompt_eval_count'), data.get('eval_count'),
                     data.get('prompt_eval_cached_count'), _seconds(data, 'prompt_eval_duration'),
                     _seconds(data, 'eval_duration'), _seconds(data, 'load_duration'), reason)


def compatible_chat(config, messages):
    start = perf_counter()
    try:
        with OpenAI(base_url=config.base_url, api_key=config.api_key,
                    timeout=config.timeout_seconds, max_retries=0) as client:
            response = client.chat.completions.create(model=config.model, messages=messages,
                         temperature=config.temperature, max_tokens=config.max_output_tokens)
    except Exception as exc:
        raise LLMError(f'Compatible LLM request failed ({type(exc).__name__})') from None
    if not response.choices:
        raise LLMError('LLM returned no choices')
    choice = response.choices[0]
    if choice.finish_reason != 'stop':
        raise LLMError('LLM did not finish normally')
    usage = getattr(response, 'usage', None)
    return LLMResult(clean_answer(choice.message.content), perf_counter()-start,
                     getattr(usage, 'prompt_tokens', None), getattr(usage, 'completion_tokens', None),
                     finish_reason=choice.finish_reason)


def generate_llm(message, system_prompt=None, *, config=None, keep_alive=None):
    config = load_llm_config() if config is None else config
    if not isinstance(message, str) or not message.strip():
        raise LLMError('LLM message must be nonempty text')
    system = system_prompt or DEFAULT_SYSTEM_PROMPT
    if not isinstance(system, str):
        raise LLMError('LLM system prompt must be text')
    messages = [{'role': 'system', 'content': system}, {'role': 'user', 'content': message}]
    if config.provider == 'ollama':
        return ollama_chat(config, messages, keep_alive=keep_alive)
    if config.provider == 'openai_compatible':
        return compatible_chat(config, messages)
    raise LLMError('Unsupported LLM provider')


def ask_gemma(message, system_prompt=None):
    """Backward-compatible entry point for all existing coach modules."""
    return generate_llm(message, system_prompt).text


def ask_gemma_structured(message, response_schema, *, config=None):
    """Dedicated native structured route; never silently retry another provider."""
    config = load_llm_config() if config is None else config
    if not isinstance(message, str) or not message.strip() or not isinstance(response_schema, dict):
        raise LLMError('Invalid structured request')
    if config.provider != 'ollama':
        raise LLMError('Structured coaching requires native Ollama provider')
    config = replace(config, temperature=0.0, thinking=False)
    messages = [{'role': 'system', 'content': 'Return only the JSON object matching the supplied schema.'},
                {'role': 'user', 'content': message}]
    return ollama_chat(config, messages, response_schema=response_schema).text
