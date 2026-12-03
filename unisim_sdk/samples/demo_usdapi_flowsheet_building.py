# Demo: usage of flowsheeting creation methods using usdapi and usdops library

import sys, os, time
from pathlib import Path


# import api
from unisimconnect.usdapi import UniSimDesign
from unisimconnect.usdops import UsdPumpOp as PumpOp

# print banner
print(60 * '-')
print(' Running Demo Case: demo_usdapi_flowsheet_building.py')
print(60 * '-')

# create usd instance
tic = time.perf_counter()
usdapp = UniSimDesign(use_logger=True, visible=True)
toc = time.perf_counter()
print(f'\nApplication startup in: {toc - tic:0.4f} seconds')

# create new case
case_path = str(Path('flowsheet_building_case.usc').resolve())
if os.path.exists(case_path): os.remove(case_path)
tic = time.perf_counter()
usdapp.add_case(case_path)
toc = time.perf_counter()
print(f'Case created in: {toc - tic:0.4f} seconds')

# get handle to basis manager
basis = usdapp.simcase.basis_manager

# initiate basis change
tic = time.perf_counter()
basis.start_basis_change()

# add component list and populate, add fluid package with property package
basis.add_component_list('test-cl')
basis.add_fluid_package('test-fp', 'PengRob')
basis.add_components('test-cl', ['H2O', 'CO2'])

# finalize basis change
basis.end_basis_change()
toc = time.perf_counter()
print(f'Basis setup in: {toc - tic:0.4f} seconds')

# place engine "on hold"
usdapp.solve_hold()

# create/add unitops and/or material/energy streams
tic = time.perf_counter()
usdapp.add_material_stream('mat1')
usdapp.add_material_stream('mat2')
usdapp.add_energy_stream('energy1')
usdapp.add_unitop('pump1', PumpOp.usd_type)

toc = time.perf_counter()
print(f'Unitops and streams created in: {toc - tic:0.4f} seconds')

# connect streams to unitop
tic = time.perf_counter()
feed = usdapp.get_stream('mat1')
product = usdapp.get_stream('mat2')
energy_in = usdapp.get_stream('energy1')
pump = PumpOp(usdapp._simcase, 'pump1')
pump.attach_FeedStream(feed)
pump_feed = pump.get_FeedStream() # must attach before getting
pump.attach_ProductStream(product)
pump.attach_EnergyStream(energy_in)

toc = time.perf_counter()
print(f'Unitops connected in: {toc - tic:0.4f} seconds')

# spec values
tic = time.perf_counter()
feed.temperature = 24.0
feed.pressure = 101.325
feed.mass_flow = 100.0
feed._actual.SetComponentFraction(0, 1.0).Result # set H2O component fraction to 1.0
pump.DeltaP = 10.0

toc = time.perf_counter()
print(f'Specs added in: {toc - tic:0.4f} seconds')

# initiate solve
tic = time.perf_counter()
usdapp.solve()
toc = time.perf_counter()
print(f'Case solved in: {toc - tic:0.4f} seconds')

# get raw status message (undocumented getter into C# side)
statusmsg = usdapp.app.GetStatusMessages().Result
print(f'Status:\n')
for s in statusmsg:
    print(s)

# save case
usdapp.simcase.save()

# close case
usdapp.simcase.close()

# quit app
usdapp.quit()
