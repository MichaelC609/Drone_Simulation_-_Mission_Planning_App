##################################################################################
# api/routes/Simulation.py:                                                      #    
#   Constructs FastAPI Response model, passing in drone data such as position,   #             
#       velocity, simulation context & time, battery, etc                        #
#   Requirement: Fast API                                                        #
##################################################################################

from fastapi import APIRouter, Request, Body, HTTPException
from api.schemas import DroneStateResponse, CommandRequest, CommandResponse
from api.command_factory import CommandFactory

router = APIRouter(prefix="/simulation", tags=["simulation"])

@router.get("/state", response_model=DroneStateResponse)
async def get_simulation_state(request: Request):
    #retrieve the simulation context and current drone state
    sim_context = request.app.state.simulation_context
    drone_state = sim_context.state_manager.getState()
    sim_time = sim_context.simulation_engine.simulation_time

    #construct drone state response object
    drone_state_response = DroneStateResponse(
        position = drone_state.position,
        velocity = drone_state.velocity,
        droneStatus = drone_state.status,
        battery = drone_state.battery,
        simulation_time = sim_time
    )

    return drone_state_response

#POST method for submittting commands to API
@router.post("/commands", response_model=CommandResponse, status_code=202)
async def submit_command(request: Request, command_request: CommandRequest = Body(...)):
    sim_context = request.app.state.simulation_context


    #pass validated command request to command creation
    internal_command = CommandFactory.create(command_request)

    #access command tracker instance
    command_tracker = sim_context.command_tracker

    command_tracker.register(internal_command)

    #retrieve and validate command record
    command_record = command_tracker.get_record(internal_command.id)

    if command_record is None:
        raise HTTPException(status_code=500, detail=
                            "Failed to retrieve registered command record")


    #add internal command to queue
    sim_context.command_queue.enqueue(internal_command)

    #construct command response for internal command
    command_response = CommandResponse(
        command_id = command_record.command_id,
        command_type = command_record.command_type,
        status = command_record.status,
        message = "Command accepted and queued for execution"
    )

    return command_response