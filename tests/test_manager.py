import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from cynthia.daemons.dman import DMan

from cynx.manager import ControllerPolicy
from cynx.nxbt import NXBTDaemon


def manager():
    dman = DMan.__new__(DMan)
    dman._DMan__running_daemons = {}
    dman._DMan__loaded_daemons = {
        "NXBTDaemon": type("Controller", (), {"MANAGER_POLICY": ControllerPolicy})
    }
    for name in ("_needs_restart", "_contained", "_intentional_stops"):
        setattr(dman, name, set())
    for name in (
        "_last_restart",
        "_recovery_attempts",
        "_healthy_since",
        "_rowan_incidents",
    ):
        setattr(dman, name, {})
    dman._rowan_snapshot = ()
    dman._shutting_down = False
    dman.stalled_daemons = Mock(return_value=[])
    return dman


def worker(alive=True):
    process = Mock()
    process.is_alive.return_value = alive
    process.exitcode = 1
    process.terminate.side_effect = lambda: setattr(
        process.is_alive, "return_value", False
    )
    return SimpleNamespace(process=process, ns=SimpleNamespace(run=True))


def test_shutdown_keeps_transport_alive_until_controller_disconnect_finishes():
    import asyncio

    events = []
    dman = DMan.__new__(DMan)
    nxbt = Mock(ns=SimpleNamespace(run=True, done=False))
    cynx = Mock(ns=SimpleNamespace(run=True, done=False))
    dman._DMan__running_daemons = {"CyNXDaemon": cynx, "NXBTDaemon": nxbt}
    dman._DMan__loaded_daemons = {
        "NXBTDaemon": type(
            "Controller",
            (),
            {"MANAGER_POLICY": ControllerPolicy, "STOP_BEFORE": ("CyNXDaemon",)},
        ),
        "CyNXDaemon": type("Transport", (), {}),
    }
    dman.resources, dman._resource_owners = {}, {}
    dman.manager = Mock()
    dman.manager.shutdown.side_effect = lambda: events.append("manager")
    nxbt.stop.side_effect = lambda: events.append("stop")

    def controller_alive():
        if not nxbt.ns.run and not nxbt.ns.done:
            assert cynx.ns.run
            events.append("disconnect")
            nxbt.ns.done = True
        return True

    def transport_alive():
        if not cynx.ns.run and not cynx.ns.done:
            assert "NXBTDaemon" not in dman.running_daemons
            events.append("release")
            cynx.ns.done = True
        return True

    nxbt.process.is_alive.side_effect = controller_alive
    cynx.process.is_alive.side_effect = transport_alive
    asyncio.run(dman.stop_daemons())

    assert events == ["stop", "disconnect", "release", "manager"]
    assert not dman.running_daemons


def test_hunt_waits_for_cv_resume_without_blocking_ordinary_input():
    async def run():
        lock = threading.Lock()
        lock.acquire()
        shared = SimpleNamespace(
            cv_resource_gate=lock,
            cv_resource_managed=True,
            cv_resource_state="running",
            cv_resume_requested=False,
        )
        daemon = NXBTDaemon.__new__(NXBTDaemon)
        daemon.uns = shared
        daemon.ns = SimpleNamespace(encounter_state={})
        daemon._encounter_ids = []
        state = SimpleNamespace(loop=False, pause=True)
        daemon._ready_control = AsyncMock(return_value=state)
        daemon.context = SimpleNamespace(
            request=AsyncMock(return_value={"ready": True})
        )
        await asyncio.wait_for(daemon.unpause(), 0.1)
        assert not state.pause

        pending = asyncio.create_task(daemon.set_loop(loop=True))
        await asyncio.sleep(0.1)
        assert not state.loop
        shared.cv_resource_state = "paused"
        lock.release()
        async with asyncio.timeout(2):
            while not shared.cv_resume_requested:
                await asyncio.sleep(0.01)
        assert not state.loop

        async def resume():
            assert lock.acquire(False)
            shared.cv_resource_state = "running"
            lock.release()

        manager = SimpleNamespace(
            uns=shared,
            manager_policies={"CVDaemon": SimpleNamespace(resume=resume)},
        )
        await ControllerPolicy(manager, "NXBTDaemon").monitor()
        await asyncio.wait_for(pending, 2)
        assert state.loop and state.pause
        daemon.context.request.assert_awaited_once_with(
            "CVDaemon", "hunt_ready", timeout=2
        )

    asyncio.run(run())


def test_failed_cv_resume_never_starts_loop():
    async def run():
        daemon = NXBTDaemon.__new__(NXBTDaemon)
        daemon.uns = SimpleNamespace(
            cv_resource_gate=threading.Lock(),
            cv_resource_managed=True,
            cv_resource_state="failed",
        )
        state = SimpleNamespace(loop=False, pause=True)
        daemon._ready_control = AsyncMock(return_value=state)
        try:
            await daemon.set_loop(loop=True)
        except Exception:
            pass
        else:
            raise AssertionError("Loop started without CV")
        assert not state.loop and state.pause

    asyncio.run(run())


def test_non_allowlisted_controller_failure_stops_cynx_and_never_restarts(caplog):
    dman = manager()
    daemon = worker(alive=False)
    dman.running_daemons["NXBTDaemon"] = daemon

    async def timeout(*args, **kwargs):
        assert daemon.ns.run is False
        assert not dman.rowan_failures
        raise TimeoutError()

    dman.request = AsyncMock(side_effect=timeout)
    dman.restart_daemon = AsyncMock()

    async def run():
        await dman._monitor_daemons_once()
        incident = dman.rowan_failures
        assert len(incident) == 1
        assert incident[0]["daemon"] == "NXBTDaemon"
        assert incident[0]["exhausted"] is True
        assert incident[0]["incident_id"]
        dman._needs_restart.add("NXBTDaemon")
        await dman._monitor_daemons_once()
        assert dman.rowan_failures == incident
        dman.request.assert_awaited_once_with(
            "CyNXDaemon", "command", command="stop", timeout=10
        )
        dman.restart_daemon.assert_not_awaited()
        assert "NXBTDaemon" not in dman.running_daemons
        assert "CyNX stop was not confirmed" in caplog.text

    asyncio.run(run())
