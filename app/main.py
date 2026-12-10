"""Run explicitly with uvicorn app.main:app. Import does not connect to Mongo."""
from contextlib import asynccontextmanager

from app.api.application import create_http_app
from app.core.api_config import APISettings
from app.core.database import init_db
from app.services.workflow.container import create_services


@asynccontextmanager
async def lifespan(app):
    settings = APISettings()
    from app.services.processing.ownership import RuntimeOwnership
    from app.services.processing.queue import ProcessingQueue
    from app.services.workflow.coordination import configure_runtime_prefix
    from app.services.workflow.rate_limits import RequestLimits
    owner = RuntimeOwnership(settings.upload_dir, settings.mongo_db_name)
    owner.acquire()
    connection = None
    try:
        connection = await init_db(settings)
        await owner.register(connection.database)
        configure_runtime_prefix(owner.token_prefix)
        app.state.services = create_services(connection.database, settings)
        app.state.services.queue = ProcessingQueue(connection.database, settings, owner)
        app.state.services.limits = RequestLimits(connection.database, settings)
        await app.state.services.limits.initialize()
        await app.state.services.jobs.runtime.prepare_semantic()
        await app.state.services.queue.start(app.state.services)
        yield
    finally:
        if getattr(app.state, 'services', None) and getattr(app.state.services, 'queue', None):
            await app.state.services.queue.stop()
        if connection:
            if getattr(app.state,'services',None):
                semantic=app.state.services.jobs.runtime.semantic
                if hasattr(semantic,'close'):semantic.close()
            connection.close()
        configure_runtime_prefix('')
        owner.close()



app = create_http_app(lifespan=lifespan)
