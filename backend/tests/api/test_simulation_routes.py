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
from uuid import UUID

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