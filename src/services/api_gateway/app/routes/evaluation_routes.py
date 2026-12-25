from fastapi import APIRouter, Depends, HTTPException

from src.services.api_gateway.app.dependencies.services import get_evaluation_service
from src.services.llm_service.app.llm_service import NothingToSearch
from src.services.query_services.app.contracts.evaluation_schemas import (
    EvaluationOverview, EvaluationRequest, EvaluationResult)
from src.services.query_services.app.handlers.evaluation_service import EvaluationService, NoEvaluationSet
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
