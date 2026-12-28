import sys
import types
from pathlib import Path
import importlib

import pytest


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
    return HandlerRegistry()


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
