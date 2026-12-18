"""APScheduler 3.x lifecycle management with bootstrap, catch-up, and deduplicated slots."""

from __future__ import annotations

import logging
import threading
from datetime import datetime
from typing import Callable, Optional
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

from committee.config import AppSettings, sanitize_secrets
from committee.service import CommitteeService

logger = logging.getLogger(__name__)


class SchedulerManager:
    """Manages daily scheduled committee runs, first-run bootstrap, and startup catch-up."""

    def __init__(
        self,
        settings: AppSettings,
        service: CommitteeService,
        now_fn: Optional[Callable[[], datetime]] = None,
    ) -> None:
        self.settings = settings
        self.service = service
        self._tz = ZoneInfo(settings.daily_analysis_timezone)
        self._now = now_fn or (lambda: datetime.now(self._tz))
        self._scheduler = BackgroundScheduler(
            timezone=self._tz,
            job_defaults={"coalesce": True, "max_instances": 1},
        )
        self._started = False
        self._bg_thread: Optional[threading.Thread] = None

    def slot_id_for_date(self, dt: datetime) -> str:
        local_dt = dt.astimezone(self._tz) if dt.tzinfo else dt.replace(tzinfo=self._tz)
        return f"{local_dt.strftime('%Y-%m-%d')}@{self.settings.daily_analysis_time}"

    def _run_job(self, trigger_type: str, slot_id: Optional[str]) -> None:
        try:
            self.service.run_committee(trigger_type=trigger_type, slot_id=slot_id)
        except Exception as exc:
            logger.error(
                "Scheduled committee run (%s, %s) failed: %s",
                trigger_type,
                slot_id,
                sanitize_secrets(str(exc), self.settings),
            )

    def _scheduled_tick(self) -> None:
        slot_id = self.slot_id_for_date(self._now())
        if self.service.store.has_slot(slot_id):
            logger.info("Skipping duplicate run for already-claimed slot %s.", slot_id)
            return
        self._run_job("SCHEDULED", slot_id)

    def start(self, run_startup_checks: bool = True) -> None:
        if self._started:
            return
        self.service.store.recover_interrupted_runs(self._now().isoformat())
        if self.settings.daily_analysis_enabled:
            hour, minute = [int(x) for x in self.settings.daily_analysis_time.split(":")]
            self._scheduler.add_job(
                self._scheduled_tick,
                trigger=CronTrigger(hour=hour, minute=minute, timezone=self._tz),
                id="finorbit_daily_committee",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
            )
            self._scheduler.start()
            self._started = True

        if run_startup_checks:
            self.evaluate_startup_triggers(async_run=True)

    def evaluate_startup_triggers(self, async_run: bool = True) -> Optional[str]:
        """Run first-launch bootstrap or missed-slot catch-up if applicable."""
        now_local = self._now()
        if now_local.tzinfo is None:
            now_local = now_local.replace(tzinfo=self._tz)
        else:
            now_local = now_local.astimezone(self._tz)

        hour, minute = [int(x) for x in self.settings.daily_analysis_time.split(":")]
        scheduled_today = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        today_slot = self.slot_id_for_date(now_local)

        trigger: Optional[tuple[str, Optional[str]]] = None
        if not self.service.store.has_any_successful_report():
            slot = today_slot if now_local >= scheduled_today else f"bootstrap-{now_local.strftime('%Y-%m-%d')}"
            if not self.service.store.has_slot(slot):
                trigger = ("BOOTSTRAP", slot)
        elif (
            self.settings.daily_analysis_enabled
            and self.settings.startup_catch_up
            and now_local >= scheduled_today
            and not self.service.store.has_slot(today_slot)
        ):
            trigger = ("CATCH_UP", today_slot)

        if trigger is None:
            return None

        trigger_type, slot_id = trigger
        if async_run:
            self._bg_thread = threading.Thread(
                target=self._run_job,
                args=(trigger_type, slot_id),
                daemon=True,
                name=f"finorbit-{trigger_type.lower()}",
            )
            self._bg_thread.start()
        else:
            self._run_job(trigger_type, slot_id)
        return trigger_type

    def shutdown(self) -> None:
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False

    def get_status(self) -> dict:
        next_run: Optional[str] = None
        if self._started:
            job = self._scheduler.get_job("finorbit_daily_committee")
            if job and job.next_run_time:
                next_run = job.next_run_time.isoformat()
        return {
            "enabled": self.settings.daily_analysis_enabled,
            "scheduler_running": self._started,
            "analysis_in_progress": self.service.is_running(),
            "daily_analysis_time": self.settings.daily_analysis_time,
            "timezone": self.settings.daily_analysis_timezone,
            "startup_catch_up": self.settings.startup_catch_up,
            "next_scheduled_run": next_run,
        }
