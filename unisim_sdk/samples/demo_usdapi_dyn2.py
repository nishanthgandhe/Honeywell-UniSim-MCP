from abc import get_cache_token
import time, os, sys

from pathlib import Path


from unisimconnect.usdapi import UniSimDesign
from unisimconnect.usdops import UsdCompressOp as UsdCompressor
from unisimconnect.usdops import UsdProcessStream

def run_sim(usdapp:UniSimDesign, strm:UsdProcessStream, run_time:float):
    ''' Example method to run simulator specified number of seconds and then sleep for that
        number of wall clock seconds minus the time taken by simulation execution  
        Adding type hints to the method signature allows us to access the intellisense for
        the passed objects '''

    tic = time.perf_counter()  # Get current time
    integrator = usdapp.simcase.integrator  # Just make the object chain simpler

    # Set how many simulation seconds we want to run
    integrator.set_run_timespan(run_time)
    # run the integrator (this will take engine "off hold") and block until run is complete
    integrator.runwait()

    # Now "Do Stuff". This could be reading/writing data from process data tables
    # In this case we are just grabbing the temp of our nominated stream
    tmp = strm.Temperature

    # Get current sim time (in secs) and onvert to hh:mm:ss to read easier
    simtime =  dynamicengine.get_time()
    simtime = time.strftime("%H:%M:%S",time.gmtime(simtime))
    # And grab the current wall clock time
    wallclocktime = time.strftime("%H:%M:%S")
    # Print latest and greatest news
    print(f'\nClock Time {wallclocktime}  Sim Time: {simtime}: Stream Temperature after {run_time} simulation secs: {tmp:0.2f} deg.C')

    # Now figure out how long these calls to the simulation took and subtract that from the simulation time executed
    # Then sleep that long so we effectively execute every run_time wall clcok seconds
    toc = time.perf_counter()   
    sim_call_time = toc-tic
    sleep_time = run_time - sim_call_time
    print(f'Simulation calls took {sim_call_time:0.4f} seconds  Sleeping {sleep_time:0.4f} seconds to align with wall clock time')
    time.sleep(sleep_time)

################################################################################################
# Main program
################################################################################################
if __name__ == '__main__':

    case_name = 'comploop.usc'
    case_path = str(Path(f'{case_name}').resolve())

    # print banner
    print(60 * '-')
    print(' Running Demo Case: demo_usdapi_dyn2.py')
    print(60 * '-')

    # create usd instance and open case
    tic = time.perf_counter()
    usdapp = UniSimDesign(case_path)
    toc = time.perf_counter()
    print(f'\nApp startup in: {toc - tic:0.4f} seconds')

    # place main engine "on hold"
    usdapp.solve_hold()

    # get reference to USD dynamic engine (integrator) for the currently opened case
    dynamicengine = usdapp.simcase.integrator

    # stop integrator if in auto mode (0) and its running, this shouldn't happen
    mymode = dynamicengine.get_mode()
    if mymode == 0 and dynamicengine.is_integrating():
        dynamicengine.freeze()

    # get a reference to objects 'K-100' and 'stream 4' for currently opened case
    k100 = UsdCompressor(usdapp.simcase, 'K-100')
    strm4 = UsdProcessStream(usdapp.simcase, '4')

    # get current compressor speed and temperature of stream 4
    speed = k100.CompressorSpeed
    inits4temp = strm4.Temperature
    print(f'Initial Stream 4 Temperature: {inits4temp:0.2f} deg.C')
    print(f'Initial Compressor Speed: {speed:0.2f} rpm')

    # change compressor speed spec
    newspeed = speed * 0.95
    k100.CompressorSpeed = newspeed
    print(f'Step in Compressor Speed to: {newspeed:0.2f} rpm')
    print(60 * '-')
    for x in range(10):
        run_sim(usdapp, strm4, 5)

    # close case
    usdapp.simcase.close()

    # quit app
    usdapp.quit()
