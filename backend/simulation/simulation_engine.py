#################################################################################
# simulation_engine.py:                                                         #    
#   Responsible for the core logic and physics of the simulation engine         #
#   contains the methods controlling the tick, command and simulation logic     #
#################################################################################


import logging

from drone.commands import CommandTypeEnum
from simulation.command_validator import CommandValidator
from simulation.exceptions import InvalidCommandStateException
from drone.command_tracker import CommandTracker

logger = logging.getLogger(__name__)


class SimulationEngine:
    #constructor method
    def __init__(self, 
                    state_manager, 
                    command_queue, handler_registry, 
                    physics_engine, 
                    command_tracker: CommandTracker, #modified to make command tracker a required arg
                    dt=0.05 
                 ):
        #injected dependencies
        self.state_manager = state_manager
        self.command_queue = command_queue
        self.handler_registry = handler_registry
        self.physics_engine = physics_engine
        self.command_tracker = command_tracker
        
        self.active_command = None  
        self.simulation_time = 0.0  #measured in seconds
        self.dt = dt  #fixed timestep value

    def tick(self):
        skip_physics = False

        # Validate a command once, when it first leaves the queue.
        if self.active_command is None:
            if not self.command_queue.isEmpty():
                command = self.command_queue.dequeue()
                print(
                    f"Dequeued command: {command.command_type}",
                    flush=True
                )

                try:
                    CommandValidator.validate(command, self.state_manager)
                except InvalidCommandStateException as exc:
                    # mark command as rejected
                    self.command_tracker.mark_rejected( command.id, str(exc) )

                    logger.warning(
                        "Rejected command %s: %s",
                        command.id,
                        exc,
                    )
                else:
                    #Mark command as running
                    self.command_tracker.mark_running(command.id)

                    self.active_command = command

        # Execute the active command without revalidating it on later ticks.
        if self.active_command is not None:
            command_type = self.active_command.command_type
            

            print(
                f"Executing command: {self.active_command.command_type}",
                flush=True
            )

            # Modified to add explicit exception handling for FAILED transition
            try:
                handler = self.handler_registry.get_handler(command_type)
                completed = handler.execute(
                    self.active_command,
                    self.state_manager,
                    self.dt
                )
            
            except Exception as exc:
                # record failure and clear command
                self.command_tracker.mark_failed(
                    self.active_command.id, 
                    str( exc )
                )
                logger.exception(
                    "Command %s failed duringe execution",
                    self.active_command.id
                )
                self.active_command = None

                raise # re-raise exception with original traceback
            
            else:
                skip_physics = command_type in (
                                CommandTypeEnum.TAKEOFF,
                                CommandTypeEnum.LAND,
                            )
                
                
                if completed:
                    self.command_tracker.mark_completed( self.active_command.id )
                    print(
                        f"DEBUG: Completed command: {self.active_command.command_type}",
                        flush=True
                    )
                    self.active_command = None


        if not skip_physics:
            self.physics_engine.update(
                self.state_manager,
                self.dt
            )

        self.simulation_time += self.dt

    def get_simulation_time(self):
        return self.simulation_time

    
