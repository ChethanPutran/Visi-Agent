from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from src.services.api_gateway.app.dependencies.services import get_evaluation_service
from src.services.llm_service.app.llm_service import NothingToSearch
from src.services.query_services.app.contracts.evaluation_schemas import (
    EvaluationOverview, EvaluationProgress, EvaluationRequest, EvaluationResult,
    EvaluationRunDetail, EvaluationStart)
from src.services.query_services.app.handlers.evaluation_service import (
    EvaluationService, NoEvaluationSet, NothingToResume, RunInProgress)
from src.shared.logging.logger import get_logger

logger = get_logger(__name__)
router = APIRouter()


@router.get("", response_model=EvaluationOverview)
async def overview(service: EvaluationService = Depends(get_evaluation_service)):
    """The sample videos, how well they were transcribed, and the sample questions"""
    try:
        return await service.overview()
    except NoEvaluationSet as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/history/{run_id}", response_model=EvaluationRunDetail)
async def run_detail(run_id: str, service: EvaluationService = Depends(get_evaluation_service)):
    """Every result of one past run"""
    try:
        return await service.run_detail(run_id)
    except NoEvaluationSet as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/run", response_model=EvaluationResult)
async def run(request: EvaluationRequest, service: EvaluationService = Depends(get_evaluation_service)):
    """Run one sample question"""
    try:
        return await service.run(request.question_id, request.mode, request.run_id)
    except NoEvaluationSet as e:
        raise HTTPException(status_code=404, detail=str(e))
    except NothingToSearch as e:
        raise HTTPException(status_code=409, detail=str(e))
    except Exception as e:
        logger.error(f"Error running evaluation question {request.question_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/runs", response_model=EvaluationProgress, status_code=202)
async def start_run(request: EvaluationStart, service: EvaluationService = Depends(get_evaluation_service)):
    """Start running every sample question in the background"""
    try:
        return await service.start_run(request.mode, request.resume)
    except (RunInProgress, NothingToResume) as e:
        raise HTTPException(status_code=409, detail=str(e))
    except NoEvaluationSet as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/runs/current", response_model=Optional[EvaluationProgress])
async def current_run(service: EvaluationService = Depends(get_evaluation_service)):
    """The latest "Run all" since the backend started, if there was one"""
    return service.progress


@router.delete("/runs/current", response_model=Optional[EvaluationProgress])
async def stop_run(service: EvaluationService = Depends(get_evaluation_service)):
    """Stop the run after its current question"""
    return service.stop_run()
