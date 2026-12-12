from __future__ import annotations

import lavalink
import pytest

from alfred.music.player import AlfredPlayer
from tests.conftest import FakeClient
from tests.conftest import FakeNode
from tests.conftest import make_track
from tests.conftest import set_position


@pytest.mark.asyncio
async def test_stop_resets_everything_and_announces_the_end(player: AlfredPlayer, client: FakeClient) -> None:
    player.current = make_track("current")
    player.queue.append(make_track("upcoming"))
    player.set_loop(AlfredPlayer.LOOP_QUEUE)
    player.set_shuffle(True)

    await player.stop()

    assert player.current is None
    assert player.queue == []
    assert player.loop == AlfredPlayer.LOOP_NONE
    assert player.shuffle is False
    assert any(isinstance(event, lavalink.QueueEndEvent) for event in client.events)


@pytest.mark.asyncio
async def test_stop_resets_state_even_when_the_node_is_unreachable(player: AlfredPlayer) -> None:
    async def explode(*_: object, **__: object) -> None:
        raise lavalink.ClientError("node is gone")

    player.node.update_player = explode  # type: ignore[method-assign]
    player.current = make_track("current")
    player.queue.append(make_track("upcoming"))

    await player.stop()

    assert player.current is None
    assert player.queue == []


async def _fail(player: AlfredPlayer, track: lavalink.AudioTrack) -> None:
    """Replay what the node sends when a track's stream dies: an exception, then a loadFailed end."""
    await player.handle_event(
        lavalink.TrackExceptionEvent(player, track, "boom", lavalink.Severity.SUSPICIOUS, "boom", "")
    )
    await player.handle_event(lavalink.TrackEndEvent(player, track, lavalink.EndReason.LOAD_FAILED))


@pytest.mark.asyncio
async def test_a_track_failing_midway_resumes_where_it_stopped(player: AlfredPlayer, node: FakeNode) -> None:
    current = make_track("current")
    upcoming = make_track("upcoming")
    player.current = current
    player.queue.append(upcoming)
    set_position(player, 90_000)

    await _fail(player, current)

    assert node.updates[-1]["encoded_track"] == current.track
    assert 90_000 <= node.updates[-1]["position"] < 91_000
    assert player.queue == [upcoming]


@pytest.mark.asyncio
async def test_a_resumed_track_that_fails_again_is_skipped(player: AlfredPlayer, node: FakeNode) -> None:
    current = make_track("current")
    upcoming = make_track("upcoming")
    player.current = current
    player.queue.append(upcoming)
    set_position(player, 90_000)
    await _fail(player, current)

    set_position(player, 120_000)
    await _fail(player, current)

    assert node.updates[-1]["encoded_track"] == upcoming.track
    assert player.queue == []


@pytest.mark.asyncio
async def test_a_track_failing_at_the_start_is_skipped(player: AlfredPlayer, node: FakeNode) -> None:
    current = make_track("current")
    upcoming = make_track("upcoming")
    player.current = current
    player.queue.append(upcoming)
    set_position(player, 500)

    await _fail(player, current)

    assert node.updates[-1]["encoded_track"] == upcoming.track
