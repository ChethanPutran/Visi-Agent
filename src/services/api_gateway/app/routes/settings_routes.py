"""Providers, and the model used for each task. Keys stay in the env file and are never sent to the page."""
import asyncio
from typing import Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from src.services.api_gateway.app.dependencies.services import get_llm_service
from src.services.llm_service.app import models
from src.services.llm_service.app.llm_service import LLMService

router = APIRouter()


class Provider(BaseModel):
    name: str
    base_url: str
    built_in: bool
    usable: bool  # has a key, or needs none
    key_name: str  # where the key goes in the env file


class TaskModel(BaseModel):
    provider: str
    model: str  # empty if frames are not read
    reasoning: str  # empty for the model's default
    levels: List[str]  # what this model takes, as far as is known without asking the provider
    from_page: bool  # otherwise the env file or a default


class ModelSettings(BaseModel):
    providers: List[Provider]
    tasks: Dict[str, TaskModel]


class Choice(BaseModel):
    provider: str = ""
    model: str = ""
    reasoning: str = ""


class Choices(BaseModel):
    answer: Optional[Choice] = None  # None: leave as it is
    judge: Optional[Choice] = None
    vision: Optional[Choice] = None


class ModelOption(BaseModel):
    name: str
    label: str
    levels: List[str]  # reasoning levels it takes


class NewProvider(BaseModel):
    name: str
    base_url: str


class Limits(BaseModel):
    daily_calls: int = Field(ge=0, le=100_000)  # 0 stops all model calls


class LimitState(Limits):
    calls_left: int  # today


def limit_state(llm_service: LLMService) -> LimitState:
    return LimitState(daily_calls=llm_service.gate.daily_limit, calls_left=llm_service.gate.remaining())


def current() -> ModelSettings:
    named = {"answer": models.answer_model_name(), "judge": models.judge_model_name(),
             "vision": models.vision_model_name()}
    tasks = {}
    for task, name in named.items():
        provider, _, model = name.partition(":")
        provider = "google" if provider == "google_genai" else provider
        tasks[task] = TaskModel(provider=provider, model=model, reasoning=models.reasoning_level(task),
                                levels=models.levels(provider, model) if model else [],
                                from_page=models.chosen_in_page(task))
    return ModelSettings(tasks=tasks, providers=[
        Provider(name=name, base_url=url, built_in=name in models.BUILT_IN, usable=models.usable(name),
                 key_name=models.key_name(name)) for name, url in models.providers().items()])


async def change(llm_service: LLMService, apply: Callable[[], None]) -> ModelSettings:
    """Make a change, all of it or none, and save it."""
    before = models.saved()
    try:
        apply()
    except models.ModelUnavailable as e:
        models.load(before)
        raise HTTPException(status_code=409, detail=str(e))
    except ValueError as e:
        models.load(before)
        raise HTTPException(status_code=422, detail=str(e))
    await llm_service.save_model_settings()
    return current()


@router.get("/models", response_model=ModelSettings)
async def get_models():
    """The providers and the models in use"""
    return current()


@router.put("/models", response_model=ModelSettings)
async def choose_models(choices: Choices, llm_service: LLMService = Depends(get_llm_service)):
    """Choose the model for one or more tasks"""
    def apply() -> None:
        for task in models.TASKS:
            choice = getattr(choices, task)
            if choice:
                models.choose(task, choice.provider, choice.model, choice.reasoning)
    return await change(llm_service, apply)


@router.post("/providers", response_model=ModelSettings)
async def add_provider(new: NewProvider, llm_service: LLMService = Depends(get_llm_service)):
    """Add an OpenAI-compatible provider"""
    return await change(llm_service, lambda: models.add_provider(new.name, new.base_url))


@router.delete("/providers/{name}", response_model=ModelSettings)
async def remove_provider(name: str, llm_service: LLMService = Depends(get_llm_service)):
    """Remove an added provider"""
    return await change(llm_service, lambda: models.remove_provider(name))


@router.get("/providers/{name}/models", response_model=List[ModelOption])
async def list_models(name: str, vision: bool = False):
    """The models a provider offers"""
    try:
        return await asyncio.to_thread(models.list_models, name, vision)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except models.ModelUnavailable as e:
        raise HTTPException(status_code=502, detail=str(e))


@router.get("/limits", response_model=LimitState)
async def get_limits(llm_service: LLMService = Depends(get_llm_service)):
    """The daily limit of model calls, and how many are left"""
    return limit_state(llm_service)


@router.put("/limits", response_model=LimitState)
async def set_limits(limits: Limits, llm_service: LLMService = Depends(get_llm_service)):
    """Change the daily limit of model calls. It applies at once."""
    models.choose_daily_limit(limits.daily_calls)
    await llm_service.save_model_settings()
    return limit_state(llm_service)
