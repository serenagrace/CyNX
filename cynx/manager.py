"""Controller-owned cleanup and failure containment policies."""

import asyncio
import logging

logger = logging.getLogger(__name__)


class ControllerPolicy:
    CONTAIN_SECONDS = 25

    def __init__(self, manager, name):
        self.manager = manager
        self.name = name
        self._cv_resume_task = None

    def initialize(self):
        self.manager.uns.controller_backend = "none"

    async def monitor(self):
        state = getattr(self.manager, "uns", None)
        if state is None or not getattr(state, "cv_resume_requested", False):
            return
        state.cv_resume_requested = False
        if self._cv_resume_task is not None and not self._cv_resume_task.done():
            return
        policy = self.manager.manager_policies.get("CVDaemon")
        if policy is None:
            state.cv_resource_state = "failed"
            return

        async def resume():
            try:
                await policy.resume()
            except Exception:
                logger.exception(
                    "Could not resume computer vision for controller looping."
                )
                state.cv_resource_state = "failed"

        self._cv_resume_task = asyncio.create_task(resume())

    async def before_stop(self):
        if self._cv_resume_task is not None and not self._cv_resume_task.done():
            self._cv_resume_task.cancel()
            await asyncio.gather(self._cv_resume_task, return_exceptions=True)
        daemon = self.manager.running_daemons.get(self.name)
        if daemon is None:
            return
        if getattr(type(daemon), "IPC_SERVICE", False):
            try:
                await self.manager.request(self.name, "stop", timeout=15)
            except Exception:
                logger.warning("Controller stop IPC unavailable.")
        else:
            daemon.stop()

    async def contain(self):
        manager = self.manager
        try:
            result = await manager.request(
                "CyNXDaemon", "command", command="stop", timeout=10
            )
            if not isinstance(result, dict) or not result.get("ok"):
                logger.error(
                    "CyNX stop was not confirmed after NXBT failure: %s", result
                )
        except Exception:
            logger.exception("CyNX stop was not confirmed after NXBT failure.")
        daemon = manager.running_daemons.get(self.name)
        if daemon is not None and daemon.process.is_alive():
            if getattr(type(daemon), "IPC_SERVICE", False):
                try:
                    await manager.request(self.name, "shutdown", timeout=2)
                except Exception:
                    logger.warning("NXBT graceful shutdown was not confirmed.")
            await asyncio.to_thread(daemon.process.join, 10)
