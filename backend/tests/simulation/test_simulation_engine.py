import sys
import types
from pathlib import Path
import importlib

import pytest

from drone.command_tracking import CommandStatusEnum
from drone.commands import SetVelocityCommand
from drone.commands import SetVelocityPayload
from simulation.handlers.set_velocity_handler import SetVelocityHandler


PROJECT_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = Path(__file__).resolve().parents[2]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

if "models" not in sys.modules:
    sys.modules["models"] = importlib.import_module("drone.models")


if "state_manager" not in sys.modules:
    state_manager_module = types.ModuleType("state_manager")

    class _PlaceholderStateManager:
        pass

    state_manager_module.StateManager = _PlaceholderStateManager
    sys.modules["state_manager"] = state_manager_module


from drone.commands import (
    CommandTypeEnum,
    TakeoffCommand,
    TakeoffPayload,
    LandCommand,
    LandingPayload,
)
from drone.state_manager import StateManager
from simulation.command_queue import CommandQueue
from simulation.handler_registry import HandlerRegistry
from simulation.handlers.takeoff_handler import TakeoffHandler
from simulation.handlers.land_handler import LandHandler
from simulation.command_validator import CommandValidator
from simulation.simulation_engine import SimulationEngine
from drone.models import DroneStatusEnum
from drone.command_tracker import CommandTracker


class FakePhysicsEngine:
    def __init__(self):
        self.update_calls = 0

    def update(self, state_manager, dt):
        self.update_calls += 1

################################
#       Fixtures               #
################################

@pytest.fixture
def command_tracker():
    return CommandTracker()

@pytest.fixture
def handler_registry():
    registry = HandlerRegistry()

    registry.register( CommandTypeEnum.TAKEOFF, TakeoffHandler )
    registry.register( CommandTypeEnum.LAND, LandHandler )
    registry.register( CommandTypeEnum.SET_VELOCITY, SetVelocityHandler )

    return registry

@pytest.fixture
def simulation_engine(command_tracker, handler_registry):
    state_manager = StateManager()
    command_queue = CommandQueue()
    physics_engine = FakePhysicsEngine()
    dt = 0.05

    return SimulationEngine(
        state_manager=state_manager,
        command_queue=command_queue,
        physics_engine=physics_engine,
        command_tracker=command_tracker,
        handler_registry=handler_registry,
        dt=dt,
    )


################################
#       Integration TESTS      #
################################

def test_integration_takeoff_reaches_target_alt(command_tracker, handler_registry):
    state_manager = StateManager()
    queue = CommandQueue()

    takeoff_command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=1.0, takeoff_speed=1.0)
    )

    command_tracker.register( takeoff_command )

    queue.enqueue( takeoff_command )

    engine = SimulationEngine(
        state_manager=state_manager,
        command_queue=queue,
        physics_engine=FakePhysicsEngine(),
        command_tracker = command_tracker,
        handler_registry=handler_registry,
        dt=0.05,
    )

    while engine.active_command is not None or not queue.isEmpty():
        engine.tick()

    assert state_manager.getState().position.z == pytest.approx(1.0)
    assert engine.active_command is None

    #verify battery and state
    state = state_manager.getState()
    assert state.status == DroneStatusEnum.ACTIVE
    assert state.battery < 100

def test_integration_landing_reaches_ground(command_tracker, handler_registry):
    #setup
    state_manager = StateManager()
    queue = CommandQueue()
    
    state_manager.updateState(
        {
            "position": {"z": 1.0},
            "status": DroneStatusEnum.ACTIVE
        }
    )

    land_command = LandCommand( payload=LandingPayload(landing_speed=1.0) )

    command_tracker.register( land_command )

    queue.enqueue( land_command )

    engine = SimulationEngine(
        state_manager=state_manager,
        command_queue=queue,
        command_tracker=command_tracker,
        handler_registry=handler_registry,
        physics_engine=FakePhysicsEngine(),
        dt=0.05,
    )

    while engine.active_command is not None or not queue.isEmpty():
        engine.tick()

    assert state_manager.getState().position.z == pytest.approx(0.0)
    assert state_manager.getState().status == DroneStatusEnum.IDLE
    assert engine.active_command is None

    assert state_manager.getState().battery < 100


def test_multiple_commands_execute_in_sequence(command_tracker, handler_registry):
    state_manager = StateManager()
    queue = CommandQueue()

    takeoff_command = TakeoffCommand(
                payload=TakeoffPayload(target_altitude=1.0, takeoff_speed=1.0)
    )
    
    land_command = LandCommand( payload=LandingPayload(landing_speed=1.0) )

    command_tracker.register(takeoff_command)
    queue.enqueue( takeoff_command )

    command_tracker.register(land_command)
    queue.enqueue( land_command )

    engine = SimulationEngine(
        state_manager=state_manager,
        command_queue=queue,
        command_tracker=command_tracker,
        handler_registry=handler_registry,
        physics_engine=FakePhysicsEngine(),
        dt=0.05,
    )

    while engine.active_command is not None or not queue.isEmpty():
        engine.tick()

    state = state_manager.getState()
    assert state.position.z == pytest.approx(0.0)
    assert state.status == DroneStatusEnum.IDLE
    assert state.battery < 100
    assert engine.active_command is None
    assert queue.isEmpty() is True


def test_simulation_time_advances_without_commands(command_tracker, handler_registry):
    state_manager = StateManager()
    queue = CommandQueue()

    handler_registry = HandlerRegistry()

    engine = SimulationEngine(
        state_manager=state_manager,
        command_queue=queue,
        command_tracker=command_tracker,
        handler_registry=handler_registry,
        physics_engine=FakePhysicsEngine(),
        dt=0.05,
    )

    assert engine.get_simulation_time() == pytest.approx(0.0)

    engine.tick()

    assert engine.get_simulation_time() == pytest.approx(0.05)


def test_active_command_blocks_next_queue_command(command_tracker, handler_registry):
    state_manager = StateManager()
    queue = CommandQueue()

    takeoff_command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=1.0, takeoff_speed=1.0)
    )

    land_command = LandCommand(
        payload=LandingPayload(landing_speed=1.0)
    )

    command_tracker.register( takeoff_command )
    queue.enqueue(takeoff_command)

    command_tracker.register( land_command )
    queue.enqueue(land_command)

    engine = SimulationEngine(
        state_manager=state_manager,
        command_queue=queue,
        command_tracker=command_tracker,
        handler_registry=handler_registry,
        physics_engine=FakePhysicsEngine(),
        dt=0.05,
    )

    engine.tick()

    assert engine.active_command is takeoff_command
    assert queue.size() == 1
    assert queue.peek() is land_command
    assert state_manager.getState().position.z == pytest.approx(0.05)


def test_rejected_takeoff_is_logged_and_does_not_skip_physics(caplog, command_tracker, handler_registry):
    state_manager = StateManager()
    state_manager.updateState({"status": DroneStatusEnum.ACTIVE})
    queue = CommandQueue()

    command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=1.0, takeoff_speed=1.0)
    )

    command_tracker.register( command )
    
    queue.enqueue(command)

    physics_engine = FakePhysicsEngine()
    engine = SimulationEngine(
        state_manager=state_manager,
        command_queue=queue,
        physics_engine=physics_engine,
        command_tracker=command_tracker,
        handler_registry=handler_registry,
        dt=0.05,
    )

    engine.tick()

    assert engine.active_command is None
    assert queue.isEmpty()
    assert state_manager.getState().position.z == pytest.approx(0.0)
    assert physics_engine.update_calls == 1
    assert engine.get_simulation_time() == pytest.approx(0.05)
    assert "Cannot execute TAKEOFF while drone status is ACTIVE" in caplog.text


def test_active_takeoff_is_not_revalidated_each_tick(monkeypatch, command_tracker, handler_registry):
    state_manager = StateManager()
    queue = CommandQueue()

    takeoff_command = TakeoffCommand( 
        payload=TakeoffPayload(target_altitude=0.1, takeoff_speed=1.0) 
    )

    command_tracker.register( takeoff_command )

    queue.enqueue( takeoff_command )

    physics_engine = FakePhysicsEngine()
    engine = SimulationEngine(
        state_manager=state_manager,
        command_queue=queue,
        command_tracker=command_tracker,
        handler_registry=handler_registry,
        physics_engine=physics_engine,
        dt=0.05,
    )

    validation_calls = 0
    validate = CommandValidator.validate

    def count_validation_calls(command, manager):
        nonlocal validation_calls
        validation_calls += 1
        return validate(command, manager)

    monkeypatch.setattr(
        CommandValidator,
        "validate",
        staticmethod(count_validation_calls),
    )

    engine.tick()
    engine.tick()

    assert engine.active_command is None
    assert state_manager.getState().position.z == pytest.approx(0.1)
    assert validation_calls == 1
    assert physics_engine.update_calls == 0


def test_command_marked_running(simulation_engine, command_tracker):
    takeoff_command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=10.0, takeoff_speed=2.0)
    )

    command_tracker.register(takeoff_command)
    simulation_engine.command_queue.enqueue(takeoff_command)

    simulation_engine.tick()

    command_record = command_tracker.get_record(takeoff_command.id)

    assert command_record.status is CommandStatusEnum.RUNNING
    assert command_record.started_at is not None
    assert command_record.finished_at is None
    assert command_record.error_message is None
    assert simulation_engine.active_command is takeoff_command


def test_running_status_persists_across_ticks(simulation_engine, command_tracker):
    takeoff_command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=10.0, takeoff_speed=2.0)
    )
    command_tracker.register(takeoff_command)
    simulation_engine.command_queue.enqueue(takeoff_command)

    simulation_engine.tick()
    first_record = command_tracker.get_record(takeoff_command.id)
    started_at = first_record.started_at

    for _ in range(5):
        simulation_engine.tick()

    latest_record = command_tracker.get_record(takeoff_command.id)

    assert latest_record.status is CommandStatusEnum.RUNNING
    assert started_at is not None
    assert latest_record.started_at == started_at
    assert latest_record.finished_at is None
    assert simulation_engine.active_command is takeoff_command
    assert simulation_engine.state_manager.getState().position.z == pytest.approx(0.6)


def test_command_marked_completed(simulation_engine, command_tracker):
    takeoff_command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=0.5, takeoff_speed=2.0)
    )
    command_tracker.register(takeoff_command)
    simulation_engine.command_queue.enqueue(takeoff_command)

    for _ in range(10):
        simulation_engine.tick()
        command_record = command_tracker.get_record(takeoff_command.id)
        if command_record.status is CommandStatusEnum.COMPLETED:
            break

    assert command_record.status is CommandStatusEnum.COMPLETED
    assert command_record.started_at is not None
    assert command_record.finished_at is not None
    assert command_record.finished_at >= command_record.started_at
    assert command_record.error_message is None
    assert simulation_engine.active_command is None
    assert simulation_engine.command_queue.isEmpty()
    assert simulation_engine.state_manager.getState().position.z == pytest.approx(0.5)


def test_invalid_command_marked_rejected(simulation_engine, command_tracker):
    land_command = LandCommand(payload=LandingPayload(landing_speed=1.0))
    command_tracker.register(land_command)
    simulation_engine.command_queue.enqueue(land_command)

    simulation_engine.tick()

    command_record = command_tracker.get_record(land_command.id)

    assert command_record.status is CommandStatusEnum.REJECTED
    assert command_record.started_at is None
    assert command_record.finished_at is not None
    assert command_record.error_message
    assert simulation_engine.active_command is None
    assert simulation_engine.command_queue.isEmpty()
    assert simulation_engine.state_manager.getState().status is DroneStatusEnum.IDLE
    assert simulation_engine.get_simulation_time() == pytest.approx(0.05)
    assert simulation_engine.physics_engine.update_calls == 1


def test_handler_exception_marks_command_failed(
    simulation_engine, command_tracker, monkeypatch
):
    takeoff_command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=10.0, takeoff_speed=2.0)
    )
    command_tracker.register(takeoff_command)
    simulation_engine.command_queue.enqueue(takeoff_command)

    def raise_handler_error(command, state_manager, dt):
        raise RuntimeError("Simulated handler failure")

    monkeypatch.setattr(TakeoffHandler, "execute", staticmethod(raise_handler_error))

    with pytest.raises(RuntimeError, match="Simulated handler failure"):
        simulation_engine.tick()

    command_record = command_tracker.get_record(takeoff_command.id)

    assert command_record.status is CommandStatusEnum.FAILED
    assert command_record.started_at is not None
    assert command_record.finished_at is not None
    assert command_record.error_message == "Simulated handler failure"
    assert simulation_engine.active_command is None
    assert simulation_engine.command_queue.isEmpty()
    assert simulation_engine.get_simulation_time() == pytest.approx(0.0)
    assert simulation_engine.physics_engine.update_calls == 0


def test_single_tick_command_lifecycle(simulation_engine, command_tracker):
    simulation_engine.state_manager.updateState(
        {
            "position": {"z": 10.0},
            "status": DroneStatusEnum.ACTIVE,
        }
    )
    velocity_command = SetVelocityCommand(
        payload=SetVelocityPayload(vx=2.0, vy=1.0, vz=0.0)
    )
    command_tracker.register(velocity_command)
    simulation_engine.command_queue.enqueue(velocity_command)

    simulation_engine.tick()

    command_record = command_tracker.get_record(velocity_command.id)
    state = simulation_engine.state_manager.getState()

    assert command_record.status is CommandStatusEnum.COMPLETED
    assert command_record.started_at is not None
    assert command_record.finished_at is not None
    assert command_record.finished_at >= command_record.started_at
    assert command_record.error_message is None
    assert simulation_engine.active_command is None
    assert state.velocity.vx == pytest.approx(2.0)
    assert state.velocity.vy == pytest.approx(1.0)
    assert state.velocity.vz == pytest.approx(0.0)
    assert simulation_engine.physics_engine.update_calls == 1


def test_queued_command_remains_queued(simulation_engine, command_tracker):
    takeoff_command = TakeoffCommand(
        payload=TakeoffPayload(target_altitude=10.0, takeoff_speed=2.0)
    )
    velocity_command = SetVelocityCommand(
        payload=SetVelocityPayload(vx=2.0, vy=0.0, vz=0.0)
    )
    for command in (takeoff_command, velocity_command):
        command_tracker.register(command)
        simulation_engine.command_queue.enqueue(command)

    for _ in range(5):
        simulation_engine.tick()

    takeoff_record = command_tracker.get_record(takeoff_command.id)
    velocity_record = command_tracker.get_record(velocity_command.id)

    assert takeoff_record.status is CommandStatusEnum.RUNNING
    assert takeoff_record.started_at is not None
    assert takeoff_record.finished_at is None
    assert takeoff_record.error_message is None
    assert velocity_record.status is CommandStatusEnum.QUEUED
    assert velocity_record.started_at is None
    assert velocity_record.finished_at is None
    assert velocity_record.error_message is None
    assert simulation_engine.active_command is takeoff_command
    assert simulation_engine.command_queue.size() == 1
    assert simulation_engine.command_queue.peek() is velocity_command


def test_sequential_command_lifecycles(simulation_engine, command_tracker):
    commands = (
        TakeoffCommand(
            payload=TakeoffPayload(target_altitude=1.0, takeoff_speed=2.0)
        ),
        SetVelocityCommand(
            payload=SetVelocityPayload(vx=2.0, vy=0.0, vz=0.0)
        ),
        LandCommand(payload=LandingPayload(landing_speed=2.0)),
    )
    for command in commands:
        command_tracker.register(command)
        simulation_engine.command_queue.enqueue(command)

    for _ in range(50):
        if (
            simulation_engine.active_command is None
            and simulation_engine.command_queue.isEmpty()
        ):
            break
        simulation_engine.tick()

    records = [command_tracker.get_record(command.id) for command in commands]

    for record in records:
        assert record.status is CommandStatusEnum.COMPLETED
        assert record.started_at is not None
        assert record.finished_at is not None
        assert record.finished_at >= record.started_at
        assert record.error_message is None

    assert simulation_engine.active_command is None
    assert simulation_engine.command_queue.isEmpty()
    state = simulation_engine.state_manager.getState()
    assert state.status is DroneStatusEnum.IDLE
    assert state.position.z == pytest.approx(0.0)
    assert state.velocity.vx == pytest.approx(0.0)
    assert state.velocity.vy == pytest.approx(0.0)
    assert state.velocity.vz == pytest.approx(0.0)
    assert records[0].finished_at <= records[1].started_at
    assert records[1].finished_at <= records[2].started_at
