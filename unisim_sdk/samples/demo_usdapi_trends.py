# Demo: usage of usdapi stripchart features

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign, StripChart
from unisimconnect.usdops import UsdProcessStream

case_name = 'comploop.usc'
case_path = str(Path(f'{case_name}').resolve())

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_trends.py')
print(60 * '-')

# create usd instance and open case
tic = time.perf_counter()
usdapp = UniSimDesign(case_path, use_logger=True)

toc = time.perf_counter()
print(f'\nApplication startup in: {toc - tic:0.4f} seconds')

chart = StripChart(usdapp.simcase, 'StripChart1')
tags = chart.get_tags()
units = chart.get_units()

integrator = usdapp.simcase.integrator
secs = integrator.get_time()
vals = chart.get_history()
print(f'Simulation Time: {secs}')
# Print out every 200th value in the 1000 value buffer
for idx, tag in enumerate(tags):
    print(f'{tag} {units[idx]} {vals[idx][::200]} ')

# Set to real time and run 5 seconds then update value
stepsize = integrator.get_step_size()
target = int (10 / stepsize)

integrator.set_multiple_step_count(target)

# Change feed pressure to provoke value changes
s15 = UsdProcessStream(usdapp.simcase, '15')
oldval = s15.Pressure
newval = 120
print(f'Changing Feed Pressure from {oldval} to {newval}')
s15.Pressure = newval

# Run for a couple of minutes - updating every 10 secs with latest values
for x in range(12):
    integrator.step_multiple()
    vals = chart.get_updates()
    secs = integrator.get_time()
    print(f'Simulation Time: {secs}')
    # Should get 20 new values for every 10 seconds - print out every fourth value
    for idx, tag in enumerate(tags):
        print(f'{tag} {units[idx]} {vals[idx][::4]} ')

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
