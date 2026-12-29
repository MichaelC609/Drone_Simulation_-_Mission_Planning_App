#################################################################################
# models.py:                                                                    #    
#   Creates the data model for a Telemetry Record - responsible for capturing.  #
#       snapshots and streamlining the history of drone telemetry data          #
# dependencies:                                                                 #
#       pydantic, uuid, datetime, /drone                                        #
#################################################################################

from pydantic import BaseModel, Field, model_validator
from uuid import UUID, uuid4
from datetime import datetime, timezone
from drone.models import Position, Velocity, DroneStatusEnum
from drone.commands import CommandTypeEnum

# class containing information necessary for 
#    telemetry data generation and streamlining
class TelemetryRecord(BaseModel):
    telemetry_id: UUID = Field(default_factory=uuid4)
    sequence_number: int = Field(ge=0)
    timestamp: datetime = Field(default_factory=lambda:datetime.now(timezone.utc))
    simulation_time: float = Field(ge=0, allow_inf_nan=False)
    position: Position
    velocity: Velocity
    heading: float = Field(ge= 0, lt=360)
    battery: float = Field(ge=0, le=100)
    status: DroneStatusEnum
    active_command_id: UUID | None = Field(default=None)
    active_command_type: CommandTypeEnum | None = Field(default=None)

    # Method for validating active command id and command type
    @model_validator(mode='after')
    def validate_active_command(self):
        if ( self.active_command_id is None ) != ( self.active_command_type  is None ):
            raise ValueError( "Active command ID and type must both be provided or both be 'None'" )

        return self

