import asyncio
from types import SimpleNamespace

import pytest
from cynthia.utils.drive import Drive
from cynthia.utils.onmessage import OnMessage
from host_support import cynthia_host, cynthia_ipc

from cynx.applications import channel_input


@pytest.fixture(autouse=True)
def register_channel_input(monkeypatch):
    monkeypatch.setitem(OnMessage.action_handlers, "nxbt", channel_input)


@pytest.mark.parametrize("forced", [False, True])
def test_named_macro_queue_preserves_or_persists_definition(
    monkeypatch, tmp_path, forced
):
    import json
    from unittest.mock import AsyncMock

    from cynx.applications import queue_macro_context
    from cynx.macros import Macro

    monkeypatch.setattr(Macro, "_macro_tree", {"custom": "A"})
    persisted = {"custom": "A"}

    async def request(peer, operation, **fields):
        if operation == "define_macro":
            persisted[fields["macro_name"]] = fields["macro"]
            (tmp_path / "macros.json").write_text(json.dumps(persisted))

    interaction = SimpleNamespace(
        client=SimpleNamespace(
            dman=SimpleNamespace(
                request=AsyncMock(side_effect=request),
                running_daemons={"NXBTDaemon": SimpleNamespace(connected=True)},
            )
        ),
        response=SimpleNamespace(defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )
    text = ("$!custom" if forced else "$custom") + "\nB"
    asyncio.run(
        queue_macro_context.callback(interaction, SimpleNamespace(content=text))
    )
    assert Macro._macro_tree["custom"] == ("B" if forced else "A")
    assert persisted == Macro._macro_tree
    operations = [
        call.args[1] for call in interaction.client.dman.request.await_args_list
    ]
    assert operations == (["define_macro", "queue"] if forced else ["queue"])
    if forced:
        assert json.loads((tmp_path / "macros.json").read_text()) == {"custom": "B"}


@pytest.mark.parametrize("source", ["context", "channel"])
def test_named_macro_definition_through_real_host_ipc(
    monkeypatch, tmp_path, cynthia_host, cynthia_ipc, source
):
    import json
    from unittest.mock import AsyncMock

    from cynx.applications import define_macro
    from cynx.macros import Macro
    from cynx.nxbt import NXBTDaemon

    monkeypatch.setattr(Macro, "_macro_tree", {})
    daemon = NXBTDaemon.__new__(NXBTDaemon)
    daemon._ready_control = AsyncMock()
    daemon.context = SimpleNamespace(drive=Drive(tmp_path))
    daemon.queue = AsyncMock(return_value=None)

    async def run():
        async with cynthia_host() as bot:
            async with cynthia_ipc(
                bot,
                {
                    "NXBTDaemon": {
                        "define_macro": daemon.define_macro,
                        "queue": daemon.queue,
                    }
                },
                running={"NXBTDaemon": SimpleNamespace(connected=True)},
            ):
                message = SimpleNamespace(content="$custom\nB")
                if source == "context":
                    event = SimpleNamespace(
                        client=bot,
                        response=SimpleNamespace(defer=AsyncMock()),
                        followup=SimpleNamespace(send=AsyncMock()),
                    )
                    await define_macro.callback(event, message)
                    daemon.queue.assert_not_awaited()
                else:
                    await channel_input(bot, message)
                    daemon.queue.assert_awaited_once()
                assert Macro._macro_tree == {"custom": "B"}
                assert json.loads((tmp_path / "macros.json").read_text()) == {
                    "custom": "B"
                }

    asyncio.run(run())


def test_define_macro_ipc_failure_does_not_leave_local_phantom(monkeypatch):
    from unittest.mock import AsyncMock

    from cynx.applications import define_macro
    from cynx.macros import Macro

    monkeypatch.setattr(Macro, "_macro_tree", {"custom": "A"})
    interaction = SimpleNamespace(
        client=SimpleNamespace(
            dman=SimpleNamespace(
                request=AsyncMock(side_effect=RuntimeError("unavailable"))
            )
        ),
        response=SimpleNamespace(defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )
    with pytest.raises(RuntimeError, match="unavailable"):
        asyncio.run(
            define_macro.callback(interaction, SimpleNamespace(content="$custom\nB"))
        )
    assert Macro._macro_tree == {"custom": "A"}


def test_onmessage_named_definition_is_uploaded_before_queue(monkeypatch):
    from unittest.mock import AsyncMock

    from cynx.macros import Macro

    monkeypatch.setattr(Macro, "_macro_tree", {})
    dman = SimpleNamespace(
        request=AsyncMock(),
        running_daemons={"NXBTDaemon": SimpleNamespace(connected=True)},
    )
    asyncio.run(
        OnMessage(action_type="nxbt").registered_action(
            SimpleNamespace(dman=dman), SimpleNamespace(content="$custom\nB")
        )
    )
    assert Macro._macro_tree == {"custom": "B"}
    assert [call.args for call in dman.request.await_args_list] == [
        ("NXBTDaemon", "define_macro"),
        ("NXBTDaemon", "queue"),
    ]


def test_onmessage_controller_input_uses_ipc_only_when_connected(monkeypatch):
    from unittest.mock import AsyncMock

    from cynx.macros import Macro

    monkeypatch.setattr(Macro, "_macro_tree", {})
    daemon = SimpleNamespace(connected=False)
    dman = SimpleNamespace(running_daemons={"NXBTDaemon": daemon}, request=AsyncMock())
    unit = OnMessage(action_type="nxbt")
    message = SimpleNamespace(content="A")
    asyncio.run(unit.registered_action(SimpleNamespace(dman=dman), message))
    dman.request.assert_not_awaited()
    daemon.connected = True
    asyncio.run(unit.registered_action(SimpleNamespace(dman=dman), message))
    dman.request.assert_awaited_once()
    assert dman.request.await_args.args == ("NXBTDaemon", "queue")
    assert isinstance(dman.request.await_args.kwargs["macro"], str)
