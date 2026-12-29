from datetime import datetime
from uuid import UUID, uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from api.routes.simulation import router
from api.simulation_context import SimulationContext
from drone.state_manager import StateManager
from simulation.command_queue import CommandQueue
from simulation.handler_registry import HandlerRegistry
from drone.command_tracking import CommandStatusEnum
from drone.commands import CommandTypeEnum
from drone.models import DroneStatusEnum

############### Simulation Context test fixture ###############
#   Constructs and reutrns a new simulation context           #
###############################################################
@pytest.fixture
def simulation_context():
    return SimulationContext(
        state_manager = StateManager(),
        command_queue = CommandQueue(),
        handler_registry = HandlerRegistry()
    )


############### FastApi app test fixture ######################
#   Constructs a controlled FastApi application               #
###############################################################
@pytest.fixture
def app(simulation_context):
    app = FastAPI()
    app.include_router(router)
    app.state.simulation_context = simulation_context
    return app

############### client test fixture ###########################
#   Provides a Test Client for sending HTTP Requests          #
###############################################################
@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client


def _assert_status_response(
    response,
    post_data,
    command_type,
    expected_status,
    command_record,
):
    assert response.status_code == 200
    response_data = response.json()

    command_id = UUID(post_data["command_id"])
    assert UUID(response_data["command_id"]) == command_id
    assert command_id == command_record.command_id
    assert response_data["command_type"] == post_data["command_type"]
    assert CommandTypeEnum(response_data["command_type"]) is command_type
    assert command_record.command_type is command_type
    assert CommandStatusEnum(response_data["status"]) is expected_status
    assert command_record.status is expected_status

    assert datetime.fromisoformat(response_data["created_at"]) == command_record.created_at
    assert command_record.created_at is not None

    expected_timestamps = {
        CommandStatusEnum.QUEUED: (False, False),
        CommandStatusEnum.RUNNING: (True, False),
        CommandStatusEnum.COMPLETED: (True, True),
        CommandStatusEnum.REJECTED: (False, True),
        CommandStatusEnum.FAILED: (True, True),
    }
    expected_started, expected_finished = expected_timestamps[expected_status]
    assert (response_data["started_at"] is not None) is expected_started
    assert (response_data["finished_at"] is not None) is expected_finished
    for field in ("started_at", "finished_at"):
        response_timestamp = (
            datetime.fromisoformat(response_data[field])
            if response_data[field] is not None
            else None
        )
        assert response_timestamp == getattr(command_record, field)

    error_expected = expected_status in (
        CommandStatusEnum.REJECTED,
        CommandStatusEnum.FAILED,
    )
    assert bool(response_data["error_message"]) is error_expected
    assert response_data["error_message"] == command_record.error_message


################# INTEGRATION TESTS ###########################

def test_submit_valid_takeoff_command(client):
    command_request = {
        "command_type": "TAKEOFF",
        "payload": {
            "target_altitude": 10.0,
            "takeoff_speed": 2.0
        }
    }

    response = client.post("/simulation/commands", json=command_request)
    assert response.status_code == 202
    response_data = response.json()

    assert "command_id" in response_data
    assert isinstance(UUID(response_data["command_id"]), UUID)
    assert response_data["command_type"] == CommandTypeEnum.TAKEOFF.value
    assert response_data["status"] == CommandStatusEnum.QUEUED.value
    assert response_data["message"] == "Command accepted and queued for execution"


def test_submitted_command_is_registered(client, simulation_context):
    command_request = {
        "command_type": "TAKEOFF",
        "payload": {
            "target_altitude": 10.0,
            "takeoff_speed": 2.0
        }
    }

    response = client.post("/simulation/commands", json=command_request)
    assert response.status_code == 202
    response_data = response.json()
    command_id = UUID(response_data["command_id"])

    command_record = simulation_context.command_tracker.get_record(command_id)

    assert command_record is not None
    assert command_record.command_id == command_id
    assert command_record.command_type == CommandTypeEnum.TAKEOFF
    assert command_record.status == CommandStatusEnum.QUEUED
    assert command_record.created_at is not None


def test_submitted_command_is_queued(client, simulation_context):
    command_request = {
        "command_type": "TAKEOFF",
        "payload": {
            "target_altitude": 10.0,
            "takeoff_speed": 2.0
        }
    }
    command_queue = simulation_context.command_queue
    assert command_queue.isEmpty()

    response = client.post("/simulation/commands", json=command_request)
    assert response.status_code == 202
    assert not command_queue.isEmpty()

    command = command_queue.dequeue()

    assert command is not None
    assert command.command_type == CommandTypeEnum.TAKEOFF
    assert command.payload.target_altitude == 10.0
    assert command.payload.takeoff_speed == 2.0
    assert command_queue.isEmpty()


def test_command_identity_consistency(client, simulation_context):
    command_request = {
        "command_type": "TAKEOFF",
        "payload": {
            "target_altitude": 10.0,
            "takeoff_speed": 2.0
        }
    }

    response = client.post("/simulation/commands", json=command_request)
    assert response.status_code == 202
    response_data = response.json()
    response_command_id = UUID(response_data["command_id"])

    command_record = simulation_context.command_tracker.get_record(response_command_id)
    queued_command = simulation_context.command_queue.dequeue()

    assert command_record is not None
    assert queued_command is not None
    assert response_command_id == command_record.command_id
    assert response_command_id == queued_command.id
    assert command_record.command_id == queued_command.id
    assert command_record.command_type == queued_command.command_type
    assert response_data["command_type"] == queued_command.command_type.value
    assert command_record.created_at == queued_command.timestamp


def test_initial_command_status(client, simulation_context):
    command_request = {
        "command_type": "TAKEOFF",
        "payload": {
            "target_altitude": 10.0,
            "takeoff_speed": 2.0
        }
    }

    response = client.post("/simulation/commands", json=command_request)
    assert response.status_code == 202
    response_data = response.json()
    command_id = UUID(response_data["command_id"])

    command_record = simulation_context.command_tracker.get_record(command_id)

    assert command_record is not None
    assert response_data["status"] == CommandStatusEnum.QUEUED.value
    assert command_record.status == CommandStatusEnum.QUEUED
    assert command_record.created_at is not None
    assert command_record.started_at is None
    assert command_record.finished_at is None
    assert command_record.error_message is None
    assert not simulation_context.command_queue.isEmpty()


def test_invalid_command_payload(client, simulation_context, monkeypatch):
    invalid_command_request = {
        "command_type": "TAKEOFF",
        "payload": {
            "target_altitude": -10.0,
            "takeoff_speed": 2.0
        }
    }

    command_queue = simulation_context.command_queue
    assert command_queue.isEmpty()

    registration_attempted = False

    def spy_register(command):
        nonlocal registration_attempted
        registration_attempted = True

    monkeypatch.setattr(
        simulation_context.command_tracker,
        "register",
        spy_register
    )

    response = client.post("/simulation/commands", json=invalid_command_request)
    response_data = response.json()

    assert response.status_code == 422
    assert "detail" in response_data
    assert any(
        "target_altitude" in error["loc"]
        for error in response_data["detail"]
    )
    assert registration_attempted is False
    assert command_queue.isEmpty()


@pytest.mark.parametrize(
    "unsupported_request",
    [
        {
            "command_type": "UNKNOWN_COMMAND",
            "payload": {}
        },
        {
            "command_type": "SET HEADING",
            "payload": {
                "target_heading": 90.0,
                "turn_rate": 2.0
            }
        }
    ]
)

def test_unsupported_command_type(
    client,
    simulation_context,
    monkeypatch,
    unsupported_request
):
    command_queue = simulation_context.command_queue
    assert command_queue.isEmpty()

    registration_attempted = False

    def spy_register(command):
        nonlocal registration_attempted
        registration_attempted = True

    monkeypatch.setattr(
        simulation_context.command_tracker,
        "register",
        spy_register
    )

    response = client.post(
        "/simulation/commands",
        json=unsupported_request
    )
    response_data = response.json()

    assert response.status_code == 422
    assert "detail" in response_data
    assert any(
        error.get("type") == "union_tag_invalid"
        or (
            error.get("type") == "literal_error"
            and "command_type" in error.get("loc", ())
        )
        for error in response_data["detail"]
    )
    assert registration_attempted is False
    assert command_queue.isEmpty()


def test_multiple_command_submissions(client, simulation_context):
    command_requests = [
        {
            "command_type": "TAKEOFF",
            "payload": {
                "target_altitude": 10.0,
                "takeoff_speed": 2.0
            }
        },
        {
            "command_type": "SET VELOCITY",
            "payload": {
                "vx": 2.0,
                "vy": 0.0,
                "vz": 0.0
            }
        },
        {
            "command_type": "LAND",
            "payload": {
                "landing_speed": 1.0
            }
        }
    ]
    command_queue = simulation_context.command_queue
    command_tracker = simulation_context.command_tracker
    submitted_command_ids = []

    assert command_queue.isEmpty()

    for command_request in command_requests:
        response = client.post("/simulation/commands", json=command_request)
        assert response.status_code == 202
        response_data = response.json()
        command_id = UUID(response_data["command_id"])
        submitted_command_ids.append(command_id)

        assert response_data["status"] == CommandStatusEnum.QUEUED.value
        assert response_data["command_type"] == command_request["command_type"]

    assert len(submitted_command_ids) == 3
    assert len(set(submitted_command_ids)) == len(submitted_command_ids)

    for command_id, command_request in zip(submitted_command_ids, command_requests):
        command_record = command_tracker.get_record(command_id)
        expected_command_type = CommandTypeEnum(command_request["command_type"])

        assert command_record is not None
        assert command_record.command_id == command_id
        assert command_record.command_type == expected_command_type
        assert command_record.status == CommandStatusEnum.QUEUED
        assert command_record.created_at is not None
        assert command_record.started_at is None
        assert command_record.finished_at is None
        assert command_record.error_message is None

    for command_id, command_request in zip(submitted_command_ids, command_requests):
        queued_command = command_queue.dequeue()

        assert queued_command is not None
        assert queued_command.id == command_id
        assert queued_command.command_type == CommandTypeEnum(command_request["command_type"])
        assert queued_command.payload.model_dump() == command_request["payload"]

    assert command_queue.isEmpty()


def test_missing_command_record(client, simulation_context, monkeypatch):
    command_request = {
        "command_type": "TAKEOFF",
        "payload": {
            "target_altitude": 10.0,
            "takeoff_speed": 2.0
        }
    }
    command_tracker = simulation_context.command_tracker
    command_queue = simulation_context.command_queue

    assert command_queue.isEmpty()

    def get_missing_record(command_id):
        return None

    monkeypatch.setattr(command_tracker, "get_record", get_missing_record)

    response = client.post("/simulation/commands", json=command_request)
    assert response.status_code == 500

    response_data = response.json()

    assert "detail" in response_data
    assert response_data["detail"] == "Failed to retrieve registered command record"
    assert "command_id" not in response_data
    assert command_queue.isEmpty()


def test_get_queued_command_status(client, simulation_context):
    command_request = {
        "command_type": CommandTypeEnum.TAKEOFF.value,
        "payload": {"target_altitude": 10.0, "takeoff_speed": 2.0},
    }

    post_response = client.post("/simulation/commands", json=command_request)
    assert post_response.status_code == 202
    post_data = post_response.json()
    command_id = UUID(post_data["command_id"])

    get_response = client.get(f"/simulation/commands/{command_id}")
    command_record = simulation_context.command_tracker.get_record(command_id)

    _assert_status_response(
        get_response,
        post_data,
        CommandTypeEnum.TAKEOFF,
        CommandStatusEnum.QUEUED,
        command_record,
    )


def test_get_running_command_status(client, simulation_context):
    command_request = {
        "command_type": CommandTypeEnum.TAKEOFF.value,
        "payload": {"target_altitude": 10.0, "takeoff_speed": 2.0},
    }

    post_response = client.post("/simulation/commands", json=command_request)
    assert post_response.status_code == 202
    post_data = post_response.json()
    command_id = UUID(post_data["command_id"])
    simulation_context.simulation_engine.tick()

    get_response = client.get(f"/simulation/commands/{command_id}")
    command_record = simulation_context.command_tracker.get_record(command_id)

    _assert_status_response(
        get_response,
        post_data,
        CommandTypeEnum.TAKEOFF,
        CommandStatusEnum.RUNNING,
        command_record,
    )


def test_get_completed_command_status(client, simulation_context):
    command_request = {
        "command_type": CommandTypeEnum.TAKEOFF.value,
        "payload": {"target_altitude": 0.1, "takeoff_speed": 2.0},
    }

    post_response = client.post("/simulation/commands", json=command_request)
    assert post_response.status_code == 202
    post_data = post_response.json()
    command_id = UUID(post_data["command_id"])

    for _ in range(20):
        simulation_context.simulation_engine.tick()
        command_record = simulation_context.command_tracker.get_record(command_id)
        if command_record.status is CommandStatusEnum.COMPLETED:
            break

    get_response = client.get(f"/simulation/commands/{command_id}")
    command_record = simulation_context.command_tracker.get_record(command_id)

    _assert_status_response(
        get_response,
        post_data,
        CommandTypeEnum.TAKEOFF,
        CommandStatusEnum.COMPLETED,
        command_record,
    )


def test_get_rejected_command_status(client, simulation_context):
    command_request = {
        "command_type": CommandTypeEnum.LAND.value,
        "payload": {"landing_speed": 1.0},
    }

    post_response = client.post("/simulation/commands", json=command_request)
    assert post_response.status_code == 202
    post_data = post_response.json()
    command_id = UUID(post_data["command_id"])
    simulation_context.simulation_engine.tick()

    get_response = client.get(f"/simulation/commands/{command_id}")
    command_record = simulation_context.command_tracker.get_record(command_id)

    _assert_status_response(
        get_response,
        post_data,
        CommandTypeEnum.LAND,
        CommandStatusEnum.REJECTED,
        command_record,
    )


def test_get_failed_command_status(
    client, simulation_context, monkeypatch
):
    command_request = {
        "command_type": CommandTypeEnum.TAKEOFF.value,
        "payload": {"target_altitude": 10.0, "takeoff_speed": 2.0},
    }

    post_response = client.post("/simulation/commands", json=command_request)
    assert post_response.status_code == 202
    post_data = post_response.json()
    command_id = UUID(post_data["command_id"])
    takeoff_handler = simulation_context.handler_registry.get_handler(
        CommandTypeEnum.TAKEOFF
    )

    def raise_handler_error(command, state_manager, dt):
        raise RuntimeError("Simulated handler failure")

    monkeypatch.setattr(takeoff_handler, "execute", raise_handler_error)

    with pytest.raises(RuntimeError, match="Simulated handler failure"):
        simulation_context.simulation_engine.tick()

    get_response = client.get(f"/simulation/commands/{command_id}")
    command_record = simulation_context.command_tracker.get_record(command_id)

    _assert_status_response(
        get_response,
        post_data,
        CommandTypeEnum.TAKEOFF,
        CommandStatusEnum.FAILED,
        command_record,
    )


def test_get_nonexistent_command_status(client):
    response = client.get(f"/simulation/commands/{uuid4()}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Command not found"}


def test_get_command_status_invalid_uuid(client):
    response = client.get("/simulation/commands/invalid-uuid")

    assert response.status_code == 422
    assert any(
        "command_id" in error["loc"]
        for error in response.json()["detail"]
    )


def test_get_command_status_does_not_mutate_state(client, simulation_context):
    command_request = {
        "command_type": CommandTypeEnum.TAKEOFF.value,
        "payload": {"target_altitude": 10.0, "takeoff_speed": 2.0},
    }

    post_response = client.post("/simulation/commands", json=command_request)
    assert post_response.status_code == 202
    command_id = UUID(post_response.json()["command_id"])

    command_record_before = simulation_context.command_tracker.get_record(command_id)
    state_before = simulation_context.state_manager.getState().model_copy(deep=True)
    queue_size_before = simulation_context.command_queue.size()
    simulation_time_before = simulation_context.simulation_engine.get_simulation_time()
    active_command_before = simulation_context.simulation_engine.active_command

    responses = [
        client.get(f"/simulation/commands/{command_id}")
        for _ in range(3)
    ]

    assert all(response.status_code == 200 for response in responses)
    assert responses[0].json() == responses[1].json() == responses[2].json()
    assert simulation_context.command_tracker.get_record(command_id) == command_record_before
    assert simulation_context.state_manager.getState() == state_before
    assert simulation_context.command_queue.size() == queue_size_before
    assert (
        simulation_context.simulation_engine.get_simulation_time()
        == simulation_time_before
    )
    assert simulation_context.simulation_engine.active_command is active_command_before


def test_command_lifecycle_end_to_end(client, simulation_context):
    command_request = {
        "command_type": CommandTypeEnum.TAKEOFF.value,
        "payload": {"target_altitude": 1.0, "takeoff_speed": 2.0},
    }

    post_response = client.post("/simulation/commands", json=command_request)
    assert post_response.status_code == 202
    post_data = post_response.json()
    command_id = UUID(post_data["command_id"])
    command_type = CommandTypeEnum.TAKEOFF
    assert post_data["command_type"] == command_type.value

    initial_response = client.get(f"/simulation/commands/{command_id}")
    initial_record = simulation_context.command_tracker.get_record(command_id)
    _assert_status_response(
        initial_response,
        post_data,
        command_type,
        CommandStatusEnum.QUEUED,
        initial_record,
    )
    initial_data = initial_response.json()
    created_at = datetime.fromisoformat(initial_data["created_at"])

    simulation_context.simulation_engine.tick()
    assert (
        simulation_context.state_manager.getState().position.z
        == pytest.approx(0.1)
    )
    assert simulation_context.simulation_engine.get_simulation_time() == pytest.approx(
        0.05
    )

    running_response = client.get(f"/simulation/commands/{command_id}")
    running_record = simulation_context.command_tracker.get_record(command_id)
    _assert_status_response(
        running_response,
        post_data,
        command_type,
        CommandStatusEnum.RUNNING,
        running_record,
    )
    running_data = running_response.json()
    started_at = datetime.fromisoformat(running_data["started_at"])

    for _ in range(20):
        simulation_context.simulation_engine.tick()
        command_record = simulation_context.command_tracker.get_record(command_id)
        if command_record.status is CommandStatusEnum.COMPLETED:
            break
    else:
        pytest.fail("TAKEOFF command did not complete within 20 additional ticks")

    completed_response = client.get(f"/simulation/commands/{command_id}")
    completed_record = simulation_context.command_tracker.get_record(command_id)
    _assert_status_response(
        completed_response,
        post_data,
        command_type,
        CommandStatusEnum.COMPLETED,
        completed_record,
    )
    completed_data = completed_response.json()
    finished_at = datetime.fromisoformat(completed_data["finished_at"])

    assert UUID(running_data["command_id"]) == command_id
    assert UUID(completed_data["command_id"]) == command_id
    assert running_data["command_type"] == completed_data["command_type"]
    assert datetime.fromisoformat(running_data["created_at"]) == created_at
    assert datetime.fromisoformat(completed_data["created_at"]) == created_at
    assert datetime.fromisoformat(completed_data["started_at"]) == started_at
    assert finished_at >= started_at
    assert simulation_context.command_queue.isEmpty()
    assert simulation_context.simulation_engine.active_command is None

    state_response = client.get("/simulation/state")
    assert state_response.status_code == 200
    state_data = state_response.json()
    assert state_data["position"]["z"] == pytest.approx(1.0)
    assert state_data["droneStatus"] == DroneStatusEnum.ACTIVE.value