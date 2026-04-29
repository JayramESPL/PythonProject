from contextlib import asynccontextmanager
import logging

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.config import get_settings
from app.logging import configure_logging
from app.services.email_ingest import EmailIntakeService
from app.services.workflow import LeadWorkflowService

logger = logging.getLogger(__name__)
scheduler = AsyncIOScheduler()


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    scheduler.add_job(run_followups, "interval", minutes=1, max_instances=1)
    scheduler.add_job(run_imap_polling, "interval", minutes=2, max_instances=1)
    scheduler.start()
    logger.info("application_started")
    yield
    scheduler.shutdown(wait=False)


async def run_followups() -> None:
    service = LeadWorkflowService(get_settings())
    sent = await service.run_due_followups()
    if sent:
        logger.info("followups_processed", extra={"sent_count": sent})


async def run_imap_polling() -> None:
    settings = get_settings()
    intake = EmailIntakeService(settings)
    leads = await intake.poll_imap_messages()
    if not leads:
        return
    workflow = LeadWorkflowService(settings)
    for lead_payload in leads:
        try:
            await workflow.intake_lead(lead_payload)
        except Exception as exc:  # noqa: BLE001
            logger.warning("imap_lead_processing_failed", extra={"error": str(exc)})


app = FastAPI(title=get_settings().app_name, lifespan=lifespan)
app.mount("/static", StaticFiles(directory="app/static"), name="static")
app.include_router(router)
