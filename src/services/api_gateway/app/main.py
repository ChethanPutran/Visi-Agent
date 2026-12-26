import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from src.services.api_gateway.app.middleware.origin import OwnPagesOnly


from src.shared.config.settings import settings
from src.shared.logging.logger import get_logger
from src.shared.storage.factories import QueueService, BlobStorageService, VectorStoreService, CacheService
from src.shared.storage.repository.catalogue import Catalogue
from src.shared.storage.repository.video_repository import VideoRepository
from src.shared.storage.base.base_vector_store import VectorStoreProvider
from src.shared.storage.providers.vector.lazy_embeddings import LazyEmbeddings
from src.shared.storage.factories.blob_storage_service import BlobStorageService
from src.shared.storage.factories.vector_storage_service import VectorStoreService
from src.services.query_services.app.handlers.query_service import QueryService
from src.services.query_services.app.handlers.evaluation_service import EvaluationService
from src.services.video_ingestion.app.handlers.video_service import VideoService
from src.services.llm_service.app.llm_service import LLMService
from src.services.video_processing.app.processors.video_pipeline import VideoPipeline
from src.shared.storage.repository.chat_repository import ChatRepository
from src.services.face_matching.app.service import FaceService
from src.services.face_matching.app.store import FaceStore
from src.services.entity_memory.app.service import EntityMemory
from src.services.motion.app.service import MotionService
from src.services.live.app.service import LiveService
from src.services.video_processing.app.processors.audio.transcriber import Transcriber
from src.services.api_gateway.app.routes import (
    video_routes,
    query_routes,
    health_routes,
    evaluation_routes,
    settings_routes,
    people_routes,
    memory_routes,
    motion_routes,
    live_routes,
)

logger = get_logger(__name__)


async def _load_search_model(provider: VectorStoreProvider) -> None:
    model = getattr(provider, "embedding_model", None)
    if not isinstance(model, LazyEmbeddings):
        return
    try:
        await asyncio.to_thread(model.model)
        logger.info("Search model loaded")
    except Exception as e:
        logger.error(f"Could not load the search model; the first question will try again: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize storage provider based on settings"""
    # Inside your dependency injection container or main.py
    storage_service = BlobStorageService(settings.STORAGE_PROVIDER) # Singleton Factory
    vector_provider = VectorStoreService(settings.VECTOR_PROVIDER) # Singleton Factory
    queue_service = QueueService(settings.QUEUE_PROVIDER, settings.QUEUE_NAME)  # Singleton Factory
    cache_service = CacheService(settings.CACHE_PROVIDER) # Singleton Factory


    video_repo = VideoRepository(storage=storage_service.provider,
                                 vector_store=vector_provider.provider,
                                 cache=cache_service.provider,
                                 catalogue=Catalogue(Path(settings.STORAGE_PATH) / "catalogue.db")
                                 )
    await video_repo.prepare()
    llm_service = LLMService(video_repo, settings.LLM_MODEL)
    await llm_service.load_model_settings()
    app.state.llm_service = llm_service
    video_service = VideoService(video_repo, queue_service.provider, llm_service,
                                 VideoPipeline(llm_service))
    chat_repo = ChatRepository(storage_service.provider, cache_service.provider)
    query_service = QueryService(llm_service, chat_repo)

    app.state.queue_service = queue_service.provider
    app.state.cache_service = cache_service.provider
    app.state.query_service = query_service
    app.state.evaluation_service = EvaluationService(llm_service, video_repo, storage_service.provider)
    app.state.memory_service = EntityMemory(video_repo)
    app.state.motion_service = MotionService(
        video_repo, Path(settings.MOTION_PACKS_DIR) if settings.MOTION_PACKS_DIR else None)
    app.state.live_service = LiveService(
        Path(settings.TEMP_DIR) / "live", lambda path: Transcriber().transcribe_audio(path)["segments"],
        vector_provider.provider.embedding_model, llm_service, video_service)
    app.state.face_service = FaceService(FaceStore(Path(settings.STORAGE_PATH) / "people"))
    app.state.video_service = video_service

    await app.state.query_service.initialize()

    # Start workers  
    await video_service.start(num_workers=1) # GPU safe = 1 worker


    # Load the search model while already serving; a question asked before it is ready waits for it
    warm_up = asyncio.create_task(_load_search_model(vector_provider.provider))

    logger.info("API gateway started")

    yield  # The app runs here

    # --- SHUTDOWN LOGIC ---
    logger.info("Shutting down workers...")
    
    # End the worker loops
    await video_service.end()
    await warm_up
    
    # Close connections
    await app.state.cache_service.close()
    logger.info("Cleanup complete. API stopped.")


def create_app() -> FastAPI:
    app = FastAPI(
        title="Video Analytics API",
        version="1.0.0",
        description="API gateway for video analytics services",
        docs_url="/docs" if settings.ENABLE_DOCS else None,
        redoc_url="/redoc" if settings.ENABLE_DOCS else None,
        openapi_url="/openapi.json" if settings.ENABLE_DOCS else None,
        lifespan=lifespan,
    )


    # Only thumbnails are public: the rest of the storage folder holds transcripts, chat and videos
    thumbnails = Path(settings.STORAGE_PATH) / "thumbnails"
    thumbnails.mkdir(parents=True, exist_ok=True)
    app.mount("/static/thumbnails", StaticFiles(directory=thumbnails), name="thumbnails")


    # There is no login, so a web page from anywhere else must not be able to use the API through the browser.
    # "*" would let every page in, so it is not honoured
    origins = [o for o in settings.CORS_ORIGINS if o != "*"] + ["http://localhost:5000", "http://127.0.0.1:5000"]
    app.add_middleware(OwnPagesOnly, origins=origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=settings.ALLOWED_HOSTS,
    )

    app.include_router(video_routes.router,
                       prefix="/api/v1/videos", tags=["videos"])
    app.include_router(query_routes.router,
                       prefix="/api/v1/query", tags=["query"])
    app.include_router(health_routes.router,
                       prefix="/api/v1/health", tags=["health"])

    app.include_router(evaluation_routes.router,
                       prefix="/api/v1/evaluation", tags=["evaluation"])
    app.include_router(settings_routes.router,
                       prefix="/api/v1/settings", tags=["settings"])
    app.include_router(people_routes.router,
                       prefix="/api/v1/people", tags=["people"])
    app.include_router(memory_routes.router,
                       prefix="/api/v1/memory", tags=["memory"])
    app.include_router(motion_routes.router,
                       prefix="/api/v1/motion", tags=["motion"])
    app.include_router(live_routes.router,
                       prefix="/api/v1/live", tags=["live"])

    return app


app = create_app()
