"""The providers, which model does each task, and how that model is built.

A model is named provider:model. "airouter" and "google_genai" are built in, and more OpenAI-compatible providers can
be added in the page. What is chosen there is kept here and overrides the env file, task by task. Keys are only ever
read from the environment or the env file. Every model is given the gate's callback by the caller.
"""
import json
import os
import re
import urllib.request
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from dotenv import dotenv_values
from langchain_core.language_models import BaseChatModel

from src.shared.config.settings import settings
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)

TASKS = ("answer", "judge", "vision")
BUILT_IN = ("airouter", "google")  # "google" is written google_genai in a model's name
RESERVED = {*BUILT_IN, "google_genai"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
GOOGLE_MODELS = ["gemini-3-flash-preview", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro"]

# How long a model thinks before it answers. "" leaves it to the model.
LEVELS = ("none", "minimal", "low", "medium", "high")
# AIRouter answers 400 to a level a model does not take, and its list does not say which. These were tried live
# (from the ai_personal_agent project's model registry); other reasoning models are offered every level.
AIROUTER_LEVELS = {
    **dict.fromkeys(("openai/gpt-5-nano", "google/gemini-3.5-flash-lite", "minimax/minimax-m3.1-flash"), ("low",)),
    **dict.fromkeys(("openai/gpt-6-luna-fast", "alibaba/qwen3.7-flash", "alibaba/qwen3.8-27b", "alibaba/qwen-3-30b",
                     "alibaba/qwen-3-14b", "nvidia/nemotron-3.5-lightning", "google/gemini-2.5-flash-lite",
                     "google/gemma-4-31b-it", "deepseek/deepseek-v4-flash-0731"), ("none", "low")),
    "inclusionai/ling-3.0-flash": LEVELS,
}
# Gemini 2.5 is given a number of thinking tokens in place of a level
GOOGLE_BUDGETS = {"none": 0, "minimal": 512, "low": 1024, "medium": 8192, "high": 24576}

_providers: Dict[str, str] = {}  # added in the page: name to base URL
_tasks: Dict[str, str] = {}  # chosen in the page: task to provider:model, "" for off
_reasoning: Dict[str, List[str]] = {}  # task to [the model it was chosen for, level]
_limits: Dict[str, int] = {}  # set in the page
_prices: Dict[str, Tuple[float, float]] = {}  # AIRouter's, kept once fetched


class ModelUnavailable(Exception):
    """The configured model or provider cannot be used."""


# --- what was chosen ---

def load(saved: dict) -> None:
    _providers.clear()
    _providers.update(saved.get("providers", {}))
    _tasks.clear()
    _tasks.update(saved.get("tasks", {}))
    _reasoning.clear()
    _reasoning.update(saved.get("reasoning", {}))
    _limits.clear()
    _limits.update(saved.get("limits", {}))


def saved() -> dict:
    return {"providers": dict(_providers), "tasks": dict(_tasks), "reasoning": dict(_reasoning), "limits": dict(_limits)}


def chosen_daily_limit() -> Optional[int]:
    """The daily limit of model calls set in the page, None to leave it to the env file."""
    return _limits.get("daily_calls")


def choose_daily_limit(calls: int) -> None:
    _limits["daily_calls"] = calls


def providers() -> Dict[str, str]:
    """Every provider with its base URL ("" for Google, which has its own client)."""
    return {"airouter": settings.AIROUTER_BASE_URL, "google": "", **_providers}


def key_name(provider: str) -> str:
    """The environment variable that holds a provider's key."""
    built_in = {"airouter": "AIROUTER_API_KEY", "google": "GEMINI_API_KEY"}
    return built_in.get(provider) or f"LLM_PROVIDERS__{provider.upper().replace('-', '_')}__API_KEY"


def api_key(provider: str) -> Optional[str]:
    if provider in BUILT_IN:
        held = settings.AIROUTER_API_KEY if provider == "airouter" else settings.GEMINI_API_KEY
        return held.get_secret_value() if held else None
    # Only this one name is read, so that adding a provider cannot hand it another provider's key
    name = key_name(provider)
    env_file = settings.model_config.get("env_file")
    return os.environ.get(name) or (dotenv_values(env_file).get(name) if env_file else None) or None


def usable(provider: str) -> bool:
    """Whether it has a key, or is a server on this machine that needs none."""
    return bool(api_key(provider)) or urlparse(providers().get(provider, "")).hostname in LOCAL_HOSTS


def add_provider(name: str, base_url: str) -> None:
    if not re.fullmatch(r"[a-z][a-z0-9_-]{1,30}", name) or name in RESERVED:
        raise ValueError("The name must be 2 to 31 lower case letters, digits, - or _, and not a built-in provider")
    url = urlparse(base_url)
    if not url.hostname or url.scheme not in ("http", "https") or (url.scheme == "http" and url.hostname not in LOCAL_HOSTS):
        raise ValueError("The address must start with https://, or http:// for a server on this machine")
    _providers[name] = base_url.rstrip("/")


def remove_provider(name: str) -> None:
    used = [task for task, model in _tasks.items() if model.startswith(f"{name}:")]
    if used:
        raise ValueError(f"{name} is used for {', '.join(used)}. Choose another model for that first")
    if _providers.pop(name, None) is None:
        raise ValueError(f"There is no added provider {name}")


def levels(provider: str, model: str, tags: Optional[list] = None) -> List[str]:
    """The reasoning levels to offer for a model. `tags` is what the provider's list says about it."""
    if provider == "airouter" and model in AIROUTER_LEVELS:
        return list(AIROUTER_LEVELS[model])
    if tags is not None and "reasoning" not in tags:
        return []
    if provider == "google" and model.startswith("gemini-2.5"):
        return [level for level in ("none", "low", "medium", "high") if level != "none" or "pro" not in model]
    if provider == "google":
        return [level for level in LEVELS if level != "none"]
    return list(LEVELS)


def choose(task: str, provider: str, model: str, reasoning: str = "") -> None:
    """Use this provider's model for a task. An empty model turns frame reading off."""
    if task not in TASKS:
        raise ValueError(f"Unknown task {task}")
    if not model.strip():
        if task != "vision":
            raise ValueError(f"Name a model for the {task} task")
        _tasks[task] = ""
        _reasoning.pop(task, None)
        return
    if provider not in providers():
        raise ValueError(f"There is no provider {provider}")
    if not usable(provider):
        raise ModelUnavailable(f"Set {key_name(provider)} in the env file to use {provider}")
    if reasoning and reasoning not in levels(provider, model.strip()):
        raise ValueError(f"{model.strip()} does not take the reasoning level {reasoning}")
    name = f"{'google_genai' if provider == 'google' else provider}:{model.strip()}"
    # A change of reasoning alone leaves the model following the env file
    if name != _task_model(task):
        _tasks[task] = name
    if reasoning:
        _reasoning[task] = [name, reasoning]
    else:
        _reasoning.pop(task, None)


def _task_model(task: str) -> str:
    return {"answer": answer_model_name, "judge": judge_model_name, "vision": vision_model_name}[task]()


def reasoning_level(task: str) -> str:
    """The level chosen for the task's model, "" for the model's default. Dropped if the model has since changed."""
    model, level = _reasoning.get(task, ["", ""])
    return level if model == _task_model(task) else ""


def chosen_in_page(task: str) -> bool:
    return task in _tasks


def answer_model_name() -> str:
    """The model that answers, as provider:model."""
    return _tasks.get("answer") or settings.ANSWER_MODEL or f"google_genai:{settings.LLM_MODEL.value}"


def judge_model_name() -> str:
    return _tasks.get("judge") or settings.JUDGE_MODEL or answer_model_name()


def vision_model_name() -> str:
    """Empty if frames are not read."""
    return _tasks["vision"] if "vision" in _tasks else settings.VISION_MODEL


# --- building and listing ---

def chat_model(name: str, callbacks: Optional[list] = None, key: Optional[str] = None,
               base_url: str = "", reasoning: str = "") -> BaseChatModel:
    from langchain.chat_models import init_chat_model

    provider, _, model = name.partition(":")
    provider = "google" if provider == "google_genai" else provider
    target = name
    if provider == "google":
        key = key or api_key(provider)
    elif provider in providers():  # all of these speak the OpenAI protocol
        target = f"openai:{model}"
        base_url = base_url or providers()[provider]
        key = key or api_key(provider)
        if not key:
            if urlparse(base_url).hostname not in LOCAL_HOSTS:  # or the client would send an OpenAI key instead
                raise ModelUnavailable(f"Cannot use {name}: set {key_name(provider)}")
            key = "not-needed"
    options = {}
    if reasoning and provider == "google" and model.startswith("gemini-2.5"):
        options["thinking_budget"] = GOOGLE_BUDGETS[reasoning]
    elif reasoning and provider == "google":
        options["thinking_level"] = reasoning
    elif reasoning and provider in providers():
        options["reasoning_effort"] = reasoning
    if key:
        options["api_key"] = key
    if base_url:
        options["base_url"] = base_url
    try:
        return init_chat_model(target, callbacks=callbacks, **options)
    except Exception as e:  # missing package, unknown provider or missing key
        raise ModelUnavailable(f"Cannot use the model {name} ({type(e).__name__}). Check its name and key, and that "
                               "the provider's LangChain package is installed") from e


def list_models(provider: str, vision: bool = False) -> List[Dict[str, Any]]:
    """Models the provider offers: name, label with the price per million tokens where it says, and reasoning levels.

    With `vision`, only those that take pictures, where it says which do. Sends the provider's key to that provider,
    and nothing else.
    """
    if provider not in providers():
        raise ValueError(f"There is no provider {provider}")
    if provider == "google":
        return [{"name": name, "label": name, "levels": levels("google", name)} for name in GOOGLE_MODELS]
    try:
        found = _catalogue(provider)
        listed = []
        for model in sorted(found, key=lambda m: m["id"]):
            # AIRouter also lists image and embedding models, which cannot be used here
            if model.get("type", "language") != "language" or (vision and "vision" not in model.get("tags", ["vision"])):
                continue
            listed.append({"name": model["id"], "label": model["id"] + _price(model.get("pricing")),
                           "levels": levels(provider, model["id"], model.get("tags"))})
        return listed
    except Exception as e:
        raise ModelUnavailable(f"Could not list the models of {provider} ({type(e).__name__}). Type the name") from e


def _catalogue(provider: str) -> List[dict]:
    key = api_key(provider)
    # AIRouter refuses Python's own client name with a 403
    headers = {"User-Agent": "visi-agent", **({"Authorization": f"Bearer {key}"} if key else {})}
    request = urllib.request.Request(f"{providers()[provider]}/models", headers=headers)
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.load(response)["data"]


def price(name: str) -> Optional[Tuple[float, float]]:
    """Dollars per million tokens, in and out, of a provider:model. None if not known: only AIRouter's is."""
    provider, _, model = name.partition(":")
    if provider != "airouter":
        return None
    if name not in _prices:
        try:
            for listed in _catalogue(provider):
                pricing = listed.get("pricing") or {}
                if "prompt" in pricing and "completion" in pricing:
                    _prices[f"{provider}:{listed['id']}"] = (float(pricing["prompt"]), float(pricing["completion"]))
        except Exception as e:  # a missing price must not stop an evaluation
            logger.warning(f"Could not read AIRouter's prices: {type(e).__name__}")
    return _prices.get(name)


def _price(pricing: Optional[dict]) -> str:
    """Dollars per million tokens, in and out, from AIRouter's form. Other forms use other units, so say nothing."""
    try:
        return f"  (${float(pricing['prompt']):.3g} in, ${float(pricing['completion']):.3g} out)"
    except (KeyError, TypeError, ValueError):
        return ""
